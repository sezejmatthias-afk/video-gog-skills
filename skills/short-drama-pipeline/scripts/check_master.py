"""Check a rendered master against delivery specs; exit 1 on any failure.

Example delivery defaults: >=1920x1080, 16:9, >=25 fps constant,
48 kHz stereo audio, duration 58-63 s, clean decode to EOF.
For 2-3 min series episodes or 9:16 vertical dramas, override --min-seconds,
--max-seconds, --min-width, --min-height, and --aspect.
"""
import argparse, json, subprocess, sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('master', type=Path)
    p.add_argument('--min-width', type=int, default=1920)
    p.add_argument('--min-height', type=int, default=1080)
    p.add_argument('--aspect', default='16:9', help='expected W:H ratio (e.g. 16:9, 9:16, or any)')
    p.add_argument('--min-fps', type=float, default=25)
    p.add_argument('--min-sample-rate', type=int, default=48000)
    p.add_argument('--min-seconds', type=float, default=58)
    p.add_argument('--max-seconds', type=float, default=63)
    p.add_argument('--json', type=Path, help='also write the report here')
    a = p.parse_args()

    info = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_type,width,height,r_frame_rate,avg_frame_rate,channels,sample_rate:format=duration',
        '-of', 'json', str(a.master)]))
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    audio = [s for s in info['streams'] if s['codec_type'] == 'audio']
    rate = lambda r: (lambda n, d: n / d if d else 0)(*map(int, r.split('/')))
    fps, avg = rate(video['r_frame_rate']), rate(video['avg_frame_rate'])
    seconds = float(info['format']['duration'])
    decode = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', str(a.master), '-f', 'null', '-'], capture_output=True)

    if a.aspect.lower() == 'any':
        aspect_ok = True
    else:
        aw, ah = map(float, a.aspect.split(':'))
        aspect_ok = abs(video['width'] / video['height'] - aw / ah) < 0.01

    sr = int(audio[0].get('sample_rate', 0)) if audio else 0
    checks = {
        'resolution': video['width'] >= a.min_width and video['height'] >= a.min_height,
        'aspect': aspect_ok,
        'fps': fps >= a.min_fps,
        'constant_fps': abs(fps - avg) < 0.01,
        'stereo': bool(audio) and audio[0].get('channels') == 2,
        'sample_rate': sr >= a.min_sample_rate,
        'duration': a.min_seconds <= seconds <= a.max_seconds,
        'clean_decode': decode.returncode == 0 and not decode.stderr.strip(),
    }
    report = {'file': a.master.name, 'width': video['width'], 'height': video['height'], 'fps': fps,
              'audio': audio[0] if audio else None, 'seconds': seconds, 'checks': checks}
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == '__main__':
    main()
