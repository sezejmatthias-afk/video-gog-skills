"""Automated Stage 4, Stage 7 & Stage 8 QC gates for short-drama-pipeline (v3.0).

Subcommands:
  cuts         Detect unexpected internal scene cuts in generated single-shot clips.
  seams        Measure visual (lum/color/SSIM) and audio-pop continuity at cut boundaries.
  label        Verify opening AI disclosure label pixel height (>=5% frame height) and clean exit.
  blind-asr    Run zero-prompt Whisper ASR (time-windowed line check + optional word timestamps).
  speed-audit  Verify gap-free integer frame coverage and uniform cinema playback speeds in edit plan JSON.
"""
import argparse, json, os, re, subprocess, sys
from pathlib import Path
import cv2
import numpy as np


def _write_json(path: Path | None, data):
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')


def _read_frames_at(video: Path, frame_indices: list[int]):
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f'Cannot open video: {video}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    wanted = sorted({max(0, min(total - 1, i)) for i in frame_indices})
    got = {}
    for idx in wanted:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if ok:
            got[idx] = frame
    cap.release()
    return fps, total, got


def _ssim_gray(a: np.ndarray, b: np.ndarray) -> float:
    ga = cv2.cvtColor(cv2.resize(a, (320, 180)), cv2.COLOR_BGR2GRAY).astype(np.float64)
    gb = cv2.cvtColor(cv2.resize(b, (320, 180)), cv2.COLOR_BGR2GRAY).astype(np.float64)
    c1, c2 = 6.5025, 58.5225
    ma, mb = ga.mean(), gb.mean()
    va, vb = ga.var(), gb.var()
    cov = ((ga - ma) * (gb - mb)).mean()
    return float(((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2)))


def _hist_corr(a: np.ndarray, b: np.ndarray) -> float:
    ha = cv2.calcHist([cv2.cvtColor(a, cv2.COLOR_BGR2HSV)], [0, 1], None, [32, 32], [0, 180, 0, 256])
    hb = cv2.calcHist([cv2.cvtColor(b, cv2.COLOR_BGR2HSV)], [0, 1], None, [32, 32], [0, 180, 0, 256])
    cv2.normalize(ha, ha)
    cv2.normalize(hb, hb)
    return float(cv2.compareHist(ha, hb, cv2.HISTCMP_CORREL))


def cmd_cuts(a):
    results = []
    failed = False
    for clip in a.clips:
        cap = cv2.VideoCapture(str(clip))
        if not cap.isOpened():
            sys.exit(f'Cannot open clip: {clip}')
        fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
        prev = None
        cuts = []
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            small = cv2.resize(frame, (320, 180))
            if prev is not None:
                diff = float(cv2.absdiff(small, prev).mean())
                if diff >= a.diff_threshold:
                    corr = _hist_corr(small, prev)
                    ssim = _ssim_gray(small, prev)
                    if corr < a.hist_threshold or diff >= a.diff_threshold * 1.6:
                        cuts.append({
                            'frame': idx, 'sec': round(idx / fps, 3),
                            'mean_diff': round(diff, 2), 'hist_corr': round(corr, 3), 'ssim': round(ssim, 3),
                        })
            prev = small
            idx += 1
        cap.release()
        passed = len(cuts) <= a.max_cuts
        if not passed:
            failed = True
        results.append({'clip': clip.name, 'fps': round(fps, 3), 'frames': idx, 'cuts': cuts, 'pass': passed})
    out = {'max_cuts': a.max_cuts, 'results': results, 'all_pass': not failed}
    _write_json(a.json, out)
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0 if not failed else 1)


def _extract_audio_pcm(video: Path, sr: int = 48000) -> np.ndarray:
    raw = subprocess.check_output([
        'ffmpeg', '-v', 'error', '-i', str(video),
        '-ac', '1', '-ar', str(sr), '-f', 'f32le', 'pipe:1'
    ])
    return np.frombuffer(raw, dtype='<f4')


def cmd_seams(a):
    cuts_info = []
    if a.plan:
        plan = json.loads(a.plan.read_text(encoding='utf-8-sig'))
        if not isinstance(plan, list):
            sys.exit('--plan must be a JSON array of shot objects with integer output frame "in"')
        for i in range(1, len(plan)):
            prev_shot, next_shot = plan[i - 1], plan[i]
            cuts_info.append({
                'frame': int(next_shot['in']),
                'from': prev_shot.get('shot', f'S{i}'),
                'to': next_shot.get('shot', f'S{i+1}'),
            })
    elif a.cuts:
        cap = cv2.VideoCapture(str(a.master))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        cap.release()
        for k, s in enumerate(a.cuts.split(','), 1):
            cuts_info.append({'frame': int(round(float(s.strip()) * fps)), 'from': f'seg{k}', 'to': f'seg{k+1}'})
    else:
        sys.exit('Provide --plan <edit_plan.json> or --cuts t1,t2,...')

    frame_need = []
    for c in cuts_info:
        f = c['frame']
        frame_need.extend([f - 1, f])
    fps, total, frames = _read_frames_at(a.master, frame_need)

    audio = _extract_audio_pcm(a.master, sr=48000)
    seams = []
    for c in cuts_info:
        f = c['frame']
        t = f / fps
        fa = frames.get(max(0, f - 1))
        fb = frames.get(min(total - 1, f))
        if fa is None or fb is None:
            continue
        la = float(cv2.cvtColor(fa, cv2.COLOR_BGR2GRAY).mean()) / 255.0
        lb = float(cv2.cvtColor(fb, cv2.COLOR_BGR2GRAY).mean()) / 255.0
        dlum = abs(la - lb)
        ssim = _ssim_gray(fa, fb)
        corr = _hist_corr(fa, fb)
        center = int(round(t * 48000))
        lo, hi = max(1, center - 240), min(len(audio) - 1, center + 240)
        max_step = float(np.max(np.abs(np.diff(audio[lo:hi])))) if hi > lo else 0.0
        flags = []
        if dlum > a.lum_warn and ssim > 0.35:
            flags.append('same_angle_lum_jump')
        if max_step > a.audio_pop_warn:
            flags.append('audio_click_risk')
        seams.append({
            'cut_frame': f, 'cut_sec': round(t, 3), 'from': c['from'], 'to': c['to'],
            'ssim': round(ssim, 3), 'hist_corr': round(corr, 3), 'dlum': round(dlum, 3),
            'audio_max_step': round(max_step, 4), 'flags': flags,
        })

    flagged = [s for s in seams if s['flags']]
    passed = len(flagged) == 0
    report = {
        'master': a.master.name, 'fps': round(fps, 3),
        'total_seams': len(seams), 'flagged_count': len(flagged), 'pass': passed, 'seams': seams,
    }
    _write_json(a.json, report)
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if (passed or not a.fail_on_flag) else 1)


def cmd_label(a):
    cap = cv2.VideoCapture(str(a.master))
    if not cap.isOpened():
        sys.exit(f'Cannot open master: {a.master}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    check_frames = [int(round(0.2 * fps)), int(round(1.0 * fps)), int(round((a.min_seconds - 0.1) * fps))]
    after_frame = int(round((a.max_seconds + 0.15) * fps))
    cap.release()
    _, _, frames = _read_frames_at(a.master, check_frames + [after_frame])

    top_h = int(h * 0.16)
    x0, x1 = int(w * 0.2), int(w * 0.8)
    heights, bright_counts = [], []
    for fidx in check_frames:
        crop = frames[fidx][:top_h, x0:x1, :]
        mask = (crop[:, :, 0] > 185) & (crop[:, :, 1] > 185) & (crop[:, :, 2] > 185)
        ys = np.where(mask.sum(axis=1) > 15)[0]
        heights.append(int(ys.max() - ys.min() + 1) if len(ys) else 0)
        bright_counts.append(int(mask.sum()))

    after_crop = frames[after_frame][:top_h, x0:x1, :]
    after_mask = (after_crop[:, :, 0] > 185) & (after_crop[:, :, 1] > 185) & (after_crop[:, :, 2] > 185)
    after_bright = int(after_mask.sum())
    label_exited = after_bright < min(bright_counts) * 0.35 if min(bright_counts) > 0 else False

    min_px = int(round(h * a.min_height_ratio))
    measured = min(heights)
    passed = measured >= min_px and label_exited
    report = {
        'master': a.master.name, 'frame_height': h, 'min_required_px': min_px,
        'sampled_frames': check_frames, 'measured_heights_px': heights, 'min_measured_px': measured,
        'after_frame': after_frame, 'after_bright_px': after_bright, 'label_exited': label_exited, 'pass': passed,
    }
    _write_json(a.json, report)
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if passed else 1)


def _clean_zh(text: str) -> str:
    text = re.sub(r'\{[^}]*\}', '', text).replace(r'\N', '')
    return re.sub(r'[^\u4e00-\u9fff0-9a-zA-Z]', '', text)


def _ass_sec(ts: str) -> float:
    h, m, s = ts.split(':')
    return int(h) * 3600 + int(m) * 60 + float(s)


def _parse_ass_dialogue(ass_path: Path, style: str) -> list[dict]:
    rows = []
    for line in ass_path.read_text(encoding='utf-8-sig').splitlines():
        if not line.startswith('Dialogue:'):
            continue
        parts = line.split(',', 9)
        if len(parts) < 10 or parts[3].strip() != style:
            continue
        rows.append({
            'start': parts[1].strip(), 'end': parts[2].strip(),
            'start_s': _ass_sec(parts[1].strip()), 'end_s': _ass_sec(parts[2].strip()),
            'text': parts[9].strip(),
        })
    return rows


def _window_char_recall(ref: str, hyp: str) -> float:
    if not ref:
        return 1.0
    pool = list(hyp)
    hits = 0
    for ch in ref:
        if ch in pool:
            pool.remove(ch)
            hits += 1
    return round(hits / len(ref), 3)


def cmd_blind_asr(a):
    cache = Path.home() / '.cache/huggingface/hub'
    bins = list(cache.glob('models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/*/model.bin'))
    if bins:
        os.environ.setdefault('HF_HUB_OFFLINE', '1')
        model_ref = str(bins[0].parent)
    else:
        model_ref = 'large-v3-turbo'
    from faster_whisper import WhisperModel
    model = WhisperModel(model_ref, device='cpu', compute_type='int8', cpu_threads=a.threads)
    segs, _ = model.transcribe(
        str(a.media), language='zh', beam_size=3,
        condition_on_previous_text=False, vad_filter=False,
        word_timestamps=a.word_timestamps,
    )
    transcript, words = [], []
    for s in segs:
        transcript.append({'start': round(s.start, 2), 'end': round(s.end, 2), 'text': s.text.strip()})
        if a.word_timestamps and s.words:
            for w in s.words:
                words.append([round(w.start, 2), round(w.end, 2), w.word])

    line_checks, low_recall = [], []
    sub_error = None
    if a.subtitles:
        sub_rows = _parse_ass_dialogue(a.subtitles, a.style)
        if not sub_rows:
            sub_error = f'No Dialogue lines matched style "{a.style}" in {a.subtitles.name}'
        for r in sub_rows:
            ref = _clean_zh(r['text'])
            if not ref:
                continue
            win_lo, win_hi = r['start_s'] - a.window_pad, r['end_s'] + a.window_pad
            win_txt = _clean_zh(''.join(seg['text'] for seg in transcript if seg['end'] >= win_lo and seg['start'] <= win_hi))
            cov = _window_char_recall(ref, win_txt)
            item = {'time': f"{r['start']}-{r['end']}", 'ref': r['text'], 'window_asr': win_txt, 'char_recall': cov}
            line_checks.append(item)
            if cov < a.min_line_recall:
                low_recall.append(item)

    passed = len(transcript) > 0 and sub_error is None and len(low_recall) == 0
    report = {
        'media': a.media.name, 'segments_count': len(transcript), 'transcript': transcript,
        'dialogue_lines_checked': len(line_checks), 'sub_error': sub_error,
        'low_recall_lines': low_recall, 'pass': passed,
    }
    if a.word_timestamps:
        report['words'] = words
    _write_json(a.json, report)
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if passed else 1)


def cmd_speed_audit(a):
    plan = json.loads(a.plan.read_text(encoding='utf-8-sig'))
    if not isinstance(plan, list) or not plan:
        sys.exit('Edit plan must be a non-empty JSON array.')
    cur = 0
    violations = []
    shots = []
    for s in plan:
        tag = s.get('shot', '?')
        fi, fo = int(s['in']), int(s['out'])
        if fi != cur:
            violations.append(f'Frame gap/overlap at {tag}: in={fi} != prev_out={cur}')
        cur = fo
        ks = s.get('knots') or []
        row = {'shot': tag, 'in': fi, 'out': fo}
        if len(ks) >= 2:
            spds = [(ks[i + 1][1] - ks[i][1]) / max(1e-4, ks[i + 1][0] - ks[i][0]) for i in range(len(ks) - 1)]
            mn, mx = round(min(spds), 3), round(max(spds), 3)
            row.update(min_speed=mn, max_speed=mx, span=round(mx - mn, 3))
            if mn < a.min_speed or mx > a.max_speed or (mx - mn) > a.max_span:
                violations.append(f'Speed out of bounds at {tag}: [{mn}x..{mx}x] span={mx-mn:.3f}')
        shots.append(row)
    if a.expected_frames is not None and cur != a.expected_frames:
        violations.append(f'Total frames {cur} != expected {a.expected_frames}')
    report = {
        'plan': a.plan.name, 'total_shots': len(shots), 'total_frames': cur,
        'violations': violations, 'pass': len(violations) == 0, 'shots': shots,
    }
    _write_json(a.json, report)
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if report['pass'] else 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)

    p_cuts = sub.add_parser('cuts', help='Detect unexpected internal scene cuts in generated clips')
    p_cuts.add_argument('clips', nargs='+', type=Path)
    p_cuts.add_argument('--max-cuts', type=int, default=0)
    p_cuts.add_argument('--diff-threshold', type=float, default=15.0)
    p_cuts.add_argument('--hist-threshold', type=float, default=0.72)
    p_cuts.add_argument('--json', type=Path)
    p_cuts.set_defaults(func=cmd_cuts)

    p_seams = sub.add_parser('seams', help='Inspect visual and audio continuity at cut boundaries')
    p_seams.add_argument('master', type=Path)
    p_seams.add_argument('--plan', type=Path)
    p_seams.add_argument('--cuts')
    p_seams.add_argument('--lum-warn', type=float, default=0.18)
    p_seams.add_argument('--audio-pop-warn', type=float, default=0.25)
    p_seams.add_argument('--fail-on-flag', action='store_true', default=True)
    p_seams.add_argument('--no-fail-on-flag', dest='fail_on_flag', action='store_false')
    p_seams.add_argument('--json', type=Path)
    p_seams.set_defaults(func=cmd_seams)

    p_lbl = sub.add_parser('label', help='Verify opening AI disclosure label height (>=5%%) and clean exit')
    p_lbl.add_argument('master', type=Path)
    p_lbl.add_argument('--min-seconds', type=float, default=2.0)
    p_lbl.add_argument('--max-seconds', type=float, default=2.5)
    p_lbl.add_argument('--min-height-ratio', type=float, default=0.05)
    p_lbl.add_argument('--json', type=Path)
    p_lbl.set_defaults(func=cmd_label)

    p_asr = sub.add_parser('blind-asr', help='Zero-prompt Whisper ASR check (time-windowed) and optional word timestamps')
    p_asr.add_argument('media', type=Path)
    p_asr.add_argument('--subtitles', type=Path)
    p_asr.add_argument('--style', default='对白')
    p_asr.add_argument('--window-pad', type=float, default=1.5)
    p_asr.add_argument('--min-line-recall', type=float, default=0.55)
    p_asr.add_argument('--word-timestamps', action='store_true')
    p_asr.add_argument('--threads', type=int, default=5)
    p_asr.add_argument('--json', type=Path)
    p_asr.set_defaults(func=cmd_blind_asr)

    p_spd = sub.add_parser('speed-audit', help='Verify gap-free frame coverage and uniform playback speeds in edit plan JSON')
    p_spd.add_argument('plan', type=Path)
    p_spd.add_argument('--expected-frames', type=int)
    p_spd.add_argument('--min-speed', type=float, default=0.85)
    p_spd.add_argument('--max-speed', type=float, default=1.30)
    p_spd.add_argument('--max-span', type=float, default=0.32)
    p_spd.add_argument('--json', type=Path)
    p_spd.set_defaults(func=cmd_speed_audit)

    a = p.parse_args()
    a.func(a)


if __name__ == '__main__':
    main()
