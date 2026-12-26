"""Digital audio processing, spectral/noise inspection, scene-context A/B auditioning, and bounded uniform-speed DTW lip-sync alignment for short-drama-pipeline (v3.0).

Subcommands:
  split       Split a continuous studio or live-action multi-line WAV on interior silence gaps.
  inspect     Analyze spectral centroid, >4kHz/>8kHz air, noise floor (p10_rms), and compare vs reference lead voice.
  ab-test     Render a 10s scene-context dialogue preview (line1 -> reply -> line2 over BGM) before master render.
  align-plan  Compute bounded uniform-speed DTW lip-sync knots [lo..hi] between source clip and dialogue mix.
"""
import argparse, json, subprocess, sys
from math import gcd
from pathlib import Path
import cv2
import numpy as np
import soundfile as sf
from scipy.ndimage import gaussian_filter1d
from scipy.signal import butter, resample_poly, sosfilt

SR = 48000
ix = lambda s: round(s * SR)


def load_mono(p: Path, target_sr: int = SR) -> np.ndarray:
    if p.suffix.lower() in ('.mp4', '.mov', '.mkv'):
        raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(p), '-ac', '1', '-ar', str(target_sr), '-f', 'f32le', '-'])
        return np.frombuffer(raw, dtype='<f4').copy()
    y, r = sf.read(p, dtype='float32')
    if y.ndim > 1:
        y = y.mean(axis=1)
    if r != target_sr:
        g = gcd(r, target_sr)
        y = resample_poly(y, target_sr // g, r // g).astype('float32')
    return y


def load_stereo(p: Path, target_sr: int = SR) -> np.ndarray:
    y, r = sf.read(p, always_2d=True, dtype='float32')
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    if r != target_sr:
        g = gcd(r, target_sr)
        y = np.stack([resample_poly(y[:, c], target_sr // g, r // g) for c in range(2)], axis=1).astype('float32')
    return y


def trim_sil(s: np.ndarray, thr: float = 0.006, pl: float = 0.03, pr: float = 0.06) -> np.ndarray:
    nz = np.where(np.abs(s) > thr)[0]
    if not len(nz):
        return s.copy()
    return s[max(0, nz[0] - ix(pl)):min(len(s), nz[-1] + ix(pr))].copy()


def fade_mono(s: np.ndarray, fi: float = 0.012, fo: float = 0.025) -> np.ndarray:
    s = s.copy()
    a, b = min(ix(fi), len(s) // 4), min(ix(fo), len(s) // 4)
    if a > 0:
        s[:a] *= np.linspace(0, 1, a, dtype='float32')
    if b > 0:
        s[-b:] *= np.linspace(1, 0, b, dtype='float32')
    return s


def norm_rms(s: np.ndarray, target: float = 0.128) -> np.ndarray:
    active = s[np.abs(s) > 0.008]
    rms = float(np.sqrt(np.mean(active ** 2))) if len(active) else 1e-4
    return (s * (target / rms)).astype('float32')


def match_live_boom_air(s: np.ndarray, hp_hz: float = 105.0, air_gain: float = 0.35) -> np.ndarray:
    """Gentle 105Hz HP + transparent 2.6-7.5kHz presence match (zero comb-filter flange)."""
    s = sosfilt(butter(2, hp_hz, fs=SR, btype='highpass', output='sos'), s).astype('float32')
    if air_gain > 0:
        air = sosfilt(butter(2, [2600.0, 7500.0], fs=SR, btype='bandpass', output='sos'), s).astype('float32')
        s = (s + air_gain * air).astype('float32')
    return s


def room_diffuse(s: np.ndarray, pan: float = 0.0) -> np.ndarray:
    """Non-comb warm wood-room reflections (24ms/48ms; avoids 14ms metallic comb filter!)."""
    pad = ix(0.16)
    out = np.zeros((len(s) + pad, 2), dtype='float32')
    out[:len(s)] = s[:, None] * np.sqrt([1.0 - pan, 1.0 + pan]).astype('float32')
    ref = sosfilt(butter(2, [240, 3000], fs=SR, btype='bandpass', output='sos'), s).astype('float32')
    for dt_s, gL, gR in [(0.024, 0.024, 0.014), (0.048, 0.014, 0.022)]:
        dt = ix(dt_s)
        out[dt:dt + len(ref), 0] += gL * ref
        out[dt:dt + len(ref), 1] += gR * ref
    return out


def cmd_split(a):
    y = load_mono(a.input)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    hop = ix(0.01)
    n_fr = len(y) // hop
    rms = np.array([float(np.sqrt(np.mean(y[i * hop:(i + 1) * hop] ** 2))) for i in range(n_fr)])
    active = rms > a.rms_thr

    # Find interior silence gaps >= min_gap
    gaps = []
    i = 0
    dur = len(y) / SR
    while i < n_fr:
        if not active[i]:
            j = i
            while j < n_fr and not active[j]:
                j += 1
            t0, t1 = i * 0.01, j * 0.01
            if (t1 - t0) >= a.min_gap and t0 > a.skip_head and t1 < dur - 0.35:
                gaps.append((t1 - t0, 0.5 * (t0 + t1), t0, t1))
            i = j
        else:
            i += 1

    # Optionally pick top (expected_lines - 1) longest gaps
    if a.expected_lines and len(gaps) >= a.expected_lines - 1:
        splits = sorted(g[1] for g in sorted(gaps, key=lambda x: x[0], reverse=True)[:a.expected_lines - 1])
    else:
        splits = [g[1] for g in gaps]

    bounds = [a.skip_head] + splits + [dur]
    written = []
    for k in range(len(bounds) - 1):
        seg = fade_mono(trim_sil(y[ix(bounds[k]):ix(bounds[k + 1])], thr=a.rms_thr * 0.6, pl=0.04, pr=0.08))
        if len(seg) / SR < 0.25:
            continue
        out_p = a.out_dir / f'{a.prefix}{len(written) + 1:02d}.wav'
        sf.write(out_p, seg, SR, subtype='PCM_24')
        written.append({'file': str(out_p), 'src_start': round(bounds[k], 3), 'src_end': round(bounds[k + 1], 3), 'dur': round(len(seg) / SR, 3)})

    report = {'input': str(a.input), 'total_dur': round(dur, 3), 'gaps_detected': len(gaps), 'clips': written}
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(report, ensure_ascii=False))


def _spectral_stats(p: Path) -> dict:
    y = load_mono(p)
    spec = np.abs(np.fft.rfft(y))
    freqs = np.fft.rfftfreq(len(y), 1 / SR)
    e = spec ** 2
    tot = float(np.sum(e)) + 1e-12
    hop = ix(0.05)
    n_fr = max(1, len(y) // hop)
    rms = np.array([float(np.sqrt(np.mean(y[i * hop:(i + 1) * hop] ** 2))) for i in range(n_fr)])
    return {
        'file': p.name,
        'dur_s': round(len(y) / SR, 3),
        'peak': round(float(np.abs(y).max()), 4),
        'centroid_hz': round(float(np.sum(freqs * e) / tot), 1),
        'low_100_400_pct': round(float(np.sum(e[(freqs >= 100) & (freqs <= 400)]) / tot) * 100, 2),
        'air_gt4k_pct': round(float(np.sum(e[freqs > 4000]) / tot) * 100, 2),
        'air_gt8k_pct': round(float(np.sum(e[freqs > 8000]) / tot) * 100, 2),
        'p10_noise_rms': round(float(np.percentile(rms, 10)), 5),
        'p90_speech_rms': round(float(np.percentile(rms, 90)), 4),
    }


def cmd_inspect(a):
    targets = [_spectral_stats(p) for p in a.inputs]
    report = {'targets': targets}
    if a.ref:
        ref = _spectral_stats(a.ref)
        report['reference'] = ref
        warnings = []
        for t in targets:
            if ref['centroid_hz'] > 1200 and t['centroid_hz'] < ref['centroid_hz'] * 0.45:
                warnings.append(f"{t['file']}: centroid {t['centroid_hz']}Hz is much darker than ref {ref['centroid_hz']}Hz (check for boxy TTS / add gentle presence match)")
            if t['p10_noise_rms'] > 0.005:
                warnings.append(f"{t['file']}: elevated noise floor p10_rms={t['p10_noise_rms']} (check footsteps/BGM bleed)")
        report['warnings'] = warnings
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(report, ensure_ascii=False))


def cmd_ab_test(a):
    s1 = norm_rms(match_live_boom_air(trim_sil(load_mono(a.line1)), air_gain=a.air_gain), 0.128)
    sr_rep = norm_rms(sosfilt(butter(2, 85.0, fs=SR, btype='highpass', output='sos'), trim_sil(load_mono(a.reply))).astype('float32'), 0.138)
    s2 = norm_rms(match_live_boom_air(trim_sil(load_mono(a.line2)), air_gain=a.air_gain), 0.128)

    total_s = 0.30 + len(s1) / SR + a.gap + len(sr_rep) / SR + a.gap + len(s2) / SR + 0.50
    buf = np.zeros((ix(total_s), 2), dtype='float32')
    if a.bgm:
        b = load_stereo(a.bgm)
        b *= (0.028 / (float(np.sqrt(np.mean(b ** 2))) + 1e-6))
        st_b = ix(a.bgm_offset)
        seg = b[st_b:st_b + len(buf)]
        buf[:len(seg)] += seg

    def put(st_arr, t0):
        idx = ix(t0)
        n = min(len(st_arr), len(buf) - idx)
        if n > 0:
            buf[idx:idx + n] += st_arr[:n]

    t1 = 0.25
    put(room_diffuse(fade_mono(s1), pan=-0.20), t1)
    t_rep = t1 + len(s1) / SR + a.gap
    put(room_diffuse(fade_mono(sr_rep), pan=0.10), t_rep)
    t2 = t_rep + len(sr_rep) / SR + a.gap
    put(room_diffuse(fade_mono(s2), pan=-0.20), t2)

    a.out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(a.out, np.clip(buf, -0.95, 0.95), SR, subtype='PCM_24')
    print(json.dumps({'out': str(a.out), 'dur_s': round(total_s, 2), 'line1_s': round(len(s1)/SR, 2), 'reply_s': round(len(sr_rep)/SR, 2), 'line2_s': round(len(s2)/SR, 2)}, ensure_ascii=False))


def _feat_100hz(x: np.ndarray):
    hop = 160
    n = len(x) // hop
    rms = np.array([np.sqrt(np.mean(x[i * hop:(i + 1) * hop] ** 2)) for i in range(n)], dtype=np.float32)
    rms = rms / (rms.max() + 1e-6) if rms.max() > 1e-4 else rms
    log_e = np.log1p(12.0 * rms) / np.log1p(12.0)
    ons = np.maximum(0.0, np.diff(log_e, prepend=log_e[0])) * 2.5
    return rms, log_e, ons


def _project_bounded_slope(t_grid, y_raw, lo, hi, y_min, y_max, iters=6):
    dt = np.diff(t_grid)
    y_target = np.asarray(y_raw, dtype=np.float64)
    spd = np.diff(y_target) / np.maximum(1e-6, dt)
    for _ in range(iters):
        spd = np.clip(spd, lo, hi)
        spd = gaussian_filter1d(spd, sigma=max(1.5, len(spd) * 0.04), mode='nearest')
    spd = np.clip(spd, lo, hi)
    out = np.empty_like(y_target)
    out[0] = 0.0
    out[1:] = np.cumsum(spd * dt)
    shift = float(np.median(y_target - out))
    lo_sh, hi_sh = y_min - float(out.min()), y_max - float(out.max())
    shift = float(np.clip(shift, lo_sh, hi_sh)) if lo_sh <= hi_sh else lo_sh
    return out + shift


def cmd_align_plan(a):
    nat = load_mono(a.video, target_sr=16000)
    mix = load_mono(a.mix, target_sr=16000)
    cap = cv2.VideoCapture(str(a.video))
    vdur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 24.0)
    cap.release()
    ref = mix[int(round(a.start * 16000)):int(round((a.start + a.dur) * 16000))].copy()
    fr, fn = _feat_100hz(ref), _feat_100hz(nat)
    N, M = len(fr[0]), len(fn[0])
    t_grid = np.linspace(0.0, a.dur, N)

    best_sc, best_par = -1e9, (0.05, 1.0)
    max_off = max(0.04, vdur - a.dur * a.lo - 0.04)
    s_lo = max(0.02, (a.hint - 0.85) if a.hint is not None else 0.02)
    s_hi = min(max_off, (a.hint + 0.85) if a.hint is not None else max_off)
    if s_lo > s_hi:
        s_lo = s_hi
    for off in np.linspace(s_lo, max(s_lo + 0.02, s_hi), 55):
        for slp in np.linspace(a.lo, a.hi, 15):
            if off + slp * a.dur > vdur - 0.02:
                continue
            j_idx = np.clip((off + slp * t_grid) * 100.0, 0, M - 1)
            av = np.interp(j_idx, np.arange(M), fn[0])
            bv = fr[0]
            if av.max() > 1e-4 and bv.max() > 1e-4:
                c = float(np.dot(av - av.mean(), bv - bv.mean()) / (np.linalg.norm(av - av.mean()) * np.linalg.norm(bv - bv.mean()) + 1e-6))
                tis = float(np.mean((bv < 0.08) & (av > 0.24)))
                sc = c - 0.65 * tis
                if sc > best_sc:
                    best_sc, best_par = sc, (float(off), float(slp))

    off0, slp0 = best_par
    u_init = (off0 + slp0 * t_grid) * 100.0
    INF, band = 1e18, 38
    dp = np.full((N, M), INF)
    ptr = np.full((N, M), -1, dtype=np.int32)
    j0c = int(round(u_init[0]))
    for j in range(max(0, j0c - 18), min(M, j0c + 19)):
        dp[0, j] = (fr[1][0] - fn[1][j]) ** 2 + 0.004 * (j - u_init[0]) ** 2
    for i in range(1, N):
        jc = int(round(u_init[i]))
        for j in range(max(0, jc - band), min(M, jc + band + 1)):
            sil_p = 0.28 if ((fr[0][i] < 0.07 and fn[0][j] > 0.18) or (fr[0][i] > 0.18 and fn[0][j] < 0.07)) else 0.0
            loc = (fr[1][i] - fn[1][j]) ** 2 + 0.30 * (fr[2][i] - fn[2][j]) ** 2 + sil_p + 0.0006 * (j - u_init[i]) ** 2
            bv, bp = INF, -1
            for dj, spen in ((0, 0.015), (1, 0.0), (2, 0.015)):
                pj = j - dj
                if 0 <= pj < M and dp[i - 1, pj] + spen < bv:
                    bv, bp = dp[i - 1, pj] + spen, pj
            if bv < INF:
                dp[i, j] = bv + loc
                ptr[i, j] = bp
    jec = int(round(u_init[-1]))
    j = max(0, jec - band) + int(np.argmin(dp[N - 1, max(0, jec - band):min(M, jec + band + 1)]))
    path = np.zeros(N)
    for i in range(N - 1, -1, -1):
        path[i] = j * 0.01
        j = max(0, ptr[i, j])

    y_sm = _project_bounded_slope(t_grid, path, lo=a.lo, hi=a.hi, y_min=0.02, y_max=vdur - 0.03)
    a_sm = np.interp(np.clip(y_sm * 100.0, 0, M - 1), np.arange(M), fn[0])
    b_v = fr[0]
    corr_sm = float(np.dot(a_sm - a_sm.mean(), b_v - b_v.mean()) / (np.linalg.norm(a_sm - a_sm.mean()) * np.linalg.norm(b_v - b_v.mean()) + 1e-6))
    tis_sm = float(np.mean((b_v < 0.08) & (a_sm > 0.24))) * 100.0

    idxs = list(range(0, N - 1, 20))
    if len(idxs) > 1 and (N - 1) - idxs[-1] < 12:
        idxs[-1] = N - 1
    else:
        idxs.append(N - 1)
    knots = [[round(float(t_grid[k]), 3), round(float(y_sm[k]), 3)] for k in idxs]
    spds = [(knots[i + 1][1] - knots[i][1]) / max(1e-4, knots[i + 1][0] - knots[i][0]) for i in range(len(knots) - 1)]
    out = {
        'video': a.video.name, 'start_s': a.start, 'dur_s': a.dur,
        'corr0': round(corr_sm, 3), 'tis_pct': round(tis_sm, 1),
        'min_speed': round(min(spds), 3), 'max_speed': round(max(spds), 3),
        'knots': knots,
    }
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(out, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)

    p_sp = sub.add_parser('split', help='Split continuous multi-line WAV/MP4 on interior silence gaps')
    p_sp.add_argument('input', type=Path)
    p_sp.add_argument('--out-dir', type=Path, required=True)
    p_sp.add_argument('--prefix', default='LINE_')
    p_sp.add_argument('--min-gap', type=float, default=0.55)
    p_sp.add_argument('--rms-thr', type=float, default=0.010)
    p_sp.add_argument('--skip-head', type=float, default=0.0, help='seconds to skip at start (e.g. footsteps)')
    p_sp.add_argument('--expected-lines', type=int, help='optional line count to select top N-1 longest gaps')
    p_sp.add_argument('--json', type=Path)
    p_sp.set_defaults(func=cmd_split)

    p_in = sub.add_parser('inspect', help='Measure spectral centroid, air ratio, and noise floor vs lead reference')
    p_in.add_argument('inputs', nargs='+', type=Path)
    p_in.add_argument('--ref', type=Path, help='lead actor WAV in the same scene for acoustic comparison')
    p_in.add_argument('--json', type=Path)
    p_in.set_defaults(func=cmd_inspect)

    p_ab = sub.add_parser('ab-test', help='Build 10s scene-context A/B dialogue test over BGM')
    p_ab.add_argument('--line1', type=Path, required=True)
    p_ab.add_argument('--reply', type=Path, required=True)
    p_ab.add_argument('--line2', type=Path, required=True)
    p_ab.add_argument('--bgm', type=Path)
    p_ab.add_argument('--bgm-offset', type=float, default=5.0)
    p_ab.add_argument('--gap', type=float, default=0.40)
    p_ab.add_argument('--air-gain', type=float, default=0.35)
    p_ab.add_argument('--out', type=Path, required=True)
    p_ab.set_defaults(func=cmd_ab_test)

    p_al = sub.add_parser('align-plan', help='Bounded uniform-speed DTW lip-sync alignment')
    p_al.add_argument('--video', type=Path, required=True)
    p_al.add_argument('--mix', type=Path, required=True)
    p_al.add_argument('--start', type=float, required=True)
    p_al.add_argument('--dur', type=float, required=True)
    p_al.add_argument('--lo', type=float, default=0.88)
    p_al.add_argument('--hi', type=float, default=1.14)
    p_al.add_argument('--hint', type=float)
    p_al.add_argument('--json', type=Path)
    p_al.set_defaults(func=cmd_align_plan)

    a = p.parse_args()
    a.func(a)


if __name__ == '__main__':
    main()
