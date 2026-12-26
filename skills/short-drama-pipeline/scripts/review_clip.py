"""Watch a generated clip at 1x, render Unicode-safe 12-frame audit grids, or export targeted 720p fix-verification slices.

Writes into --out:
  - Default: 1x contact sheets (every 4th frame per 2s) + <stem>_原速解码.json + optional ffplay clock JSON.
  - --grid12: fast 4x3 timestamped 12-frame audit grid (<stem>_12f_grid.jpg) saved via Unicode-safe imencode.
  - --slice START,DUR,NAME (repeatable): targeted 720p verification clips from a master MP4.
  - --zoom x0,y0,x1,y1 --frames 24,48,...: cropped detail sheet.
"""
import argparse, json, os, re, subprocess, time
from io import BytesIO
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw


def probe(clip):
    return json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                               'stream=width,height,nb_frames,r_frame_rate,duration', '-of', 'json', str(clip)]))['streams'][0]


def save_grid12(clip: Path, out_dir: Path) -> Path:
    cap = cv2.VideoCapture(str(clip))
    if not cap.isOpened():
        raise RuntimeError(f'Cannot open clip: {clip}')
    nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 480
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 270
    scale = min(480 / width, 360 / height)
    tile_width = max(1, round(width * scale))
    tile_height = max(1, round(height * scale))
    idxs = np.linspace(0, max(0, nf - 1), 12).round().astype(int)
    tiles = []
    for idx in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, fr = cap.read()
        if not ok:
            fr = np.zeros((tile_height, tile_width, 3), dtype=np.uint8)
        else:
            fr = cv2.resize(fr, (tile_width, tile_height), interpolation=cv2.INTER_AREA)
        label = f'{idx / fps:.2f} s'
        label_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, .55, 1)[0][0]
        cv2.rectangle(fr, (5, 5), (label_width + 17, 26), (22, 24, 36), cv2.FILLED)
        cv2.putText(fr, label, (10, 20), cv2.FONT_HERSHEY_SIMPLEX, .55, (245, 243, 243), 1, cv2.LINE_AA)
        tiles.append(fr)
    cap.release()
    grid = np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, 12, 4)])
    ok, buf = cv2.imencode('.jpg', grid, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    out_jpg = out_dir / f'{clip.stem}_12f_grid.jpg'
    out_jpg.write_bytes(buf.tobytes())
    return out_jpg


def export_slices(clip: Path, out_dir: Path, slice_specs: list[str]) -> list[str]:
    exported = []
    for spec in slice_specs:
        parts = [x.strip() for x in spec.split(',', 2)]
        if len(parts) != 3:
            raise ValueError(f'Invalid --slice spec "{spec}"; expected START,DUR,FILENAME')
        ss, dur, name = parts
        dst = out_dir / name
        subprocess.check_call([
            'ffmpeg', '-y', '-v', 'error', '-ss', ss, '-t', dur, '-i', str(clip),
            '-vf', 'scale=1280:720', '-c:v', 'libx264', '-crf', '18', '-preset', 'fast',
            '-c:a', 'aac', '-b:a', '192k', str(dst),
        ])
        exported.append(str(dst))
    return exported


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('clip', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--grid12', action='store_true', help='write fast 4x3 12-frame Unicode-safe audit grid')
    p.add_argument('--slice', action='append', default=[], help='export 720p verification clip: START,DUR,FILENAME (repeatable)')
    p.add_argument('--skip-1x', action='store_true', help='skip full 1x decode sheets when only exporting --grid12 or --slice')
    p.add_argument('--zoom', help='normalized crop x0,y0,x1,y1')
    p.add_argument('--frames', help='comma-separated frame numbers for the zoom sheet')
    p.add_argument('--no-player', action='store_true')
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    stem, media = a.clip.stem, probe(a.clip)
    num, den = map(int, media['r_frame_rate'].split('/'))
    fps = num / den

    summary = {'clip': a.clip.name, 'fps': round(fps, 3)}
    if a.grid12:
        summary['grid12'] = str(save_grid12(a.clip, a.out))
    if a.slice:
        summary['slices'] = export_slices(a.clip, a.out, a.slice)
    if a.skip_1x or (a.slice and not a.grid12 and a.no_player):
        print(json.dumps(summary, ensure_ascii=False))
        return

    w, h = 384, 216
    proc = subprocess.Popen(['ffmpeg', '-nostdin', '-loglevel', 'error', '-readrate', '1', '-i', str(a.clip), '-an',
                             '-vf', f'scale={w}:{h}', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
    frames, arrivals, start = [], [], time.monotonic()
    while chunk := proc.stdout.read(w * h * 3):
        frames.append(Image.frombytes('RGB', (w, h), chunk))
        arrivals.append(round(time.monotonic() - start, 3))
    assert proc.wait() == 0 and frames
    per_sheet = int(round(fps * 2))
    for first in range(0, len(frames), per_sheet):
        picks = list(range(first, min(first + per_sheet, len(frames)), 4))
        sheet = Image.new('RGB', (w * 3, ((len(picks) + 2) // 3) * (h + 22)), '#181818')
        draw = ImageDraw.Draw(sheet)
        for k, i in enumerate(picks):
            x, y = (k % 3) * w, (k // 3) * (h + 22)
            sheet.paste(frames[i], (x, y))
            draw.text((x + 6, y + h + 3), f'{stem}  {i / fps:.3f}s  f{i:03}', fill='white')
        sheet.save(a.out / f'{stem}_{first:03}.jpg', quality=91)
    record = {'clip': a.clip.name, 'media': media, 'frames_decoded': len(frames), 'wall_seconds': arrivals[-1],
              'frame_arrival_wall_s': arrivals}
    (a.out / f'{stem}_原速解码.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf8')
    if a.zoom and a.frames:
        box = [float(v) for v in a.zoom.split(',')]
        picks = [int(v) for v in a.frames.split(',')]
        crops = []
        for i in picks:
            full = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(a.clip), '-vf', f'select=eq(n\\,{i})',
                                            '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', '-'])
            im = Image.open(BytesIO(full)).convert('RGB')
            W, H = im.size
            crops.append(im.crop((int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H))))
        cw, ch = crops[0].size
        sheet = Image.new('RGB', (cw * 3, ((len(crops) + 2) // 3) * (ch + 22)), '#181818')
        draw = ImageDraw.Draw(sheet)
        for k, (i, im) in enumerate(zip(picks, crops)):
            x, y = (k % 3) * cw, (k // 3) * (ch + 22)
            sheet.paste(im, (x, y))
            draw.text((x + 6, y + ch + 3), f'f{i}  {i / fps:.2f}s', fill='white')
        sheet.save(a.out / f'{stem}_局部.jpg', quality=93)
    if not a.no_player:
        env = dict(os.environ, SDL_VIDEODRIVER='offscreen', SDL_AUDIODRIVER='dummy')
        t0 = time.monotonic()
        run = subprocess.run(['ffplay', '-hide_banner', '-autoexit', '-an', '-sync', 'video', '-stats', str(a.clip)],
                             env=env, capture_output=True, timeout=600)
        ticks = re.findall(r'([-0-9.]+) M-V:\s*([-0-9.]+) fd=\s*([0-9]+)', run.stderr.decode('utf8', 'replace'))
        player = {'clip': a.clip.name, 'exit': run.returncode, 'wall_seconds': round(time.monotonic() - t0, 2),
                  'last_clock_s': float(ticks[-1][0]) if ticks else None,
                  'max_reported_framedrops': max((int(x[2]) for x in ticks), default=None)}
        (a.out / f'{stem}_播放器.json').write_text(json.dumps(player, ensure_ascii=False, indent=2), encoding='utf8')
    summary.update(frames=len(frames), wall_s=arrivals[-1])
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
