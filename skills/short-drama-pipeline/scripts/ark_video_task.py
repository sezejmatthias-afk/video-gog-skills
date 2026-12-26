"""Submit or poll Volcengine Ark video/image/audio generation tasks with idempotency, API-contract guards, rate-limiting, and redaction.

Subcommands:
  submit   Submit Seedance video task(s) from <stem>_wire.json (ArkCLI default, or --direct-ark REST).
  poll     Poll existing Seedance video task(s) recorded in <stem>_提交.json and download MP4.
  image    Run Seedream 5.5 2K image generation / pixel-locked image-to-image editing (--direct-ark).
  audio    Run Seed Audio 1.5 studio voice generation / cloning and normalize to 48kHz mono PCM_24.

Files beside each other in --dir:
  <stem>_wire.json    request body (redacted copy when direct-ark)
  <stem>_提交.json     creation receipt guard (exists => never POST again)
  <stem>_任务.json     latest polled task state (redacted)
  <stem>.mp4/.jpg/.wav downloaded media artifact
"""
import argparse, base64, datetime, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
from decimal import Decimal
from pathlib import Path

ARK_BASE = 'https://ark.cn-beijing.volces.com/api/v3'
_LAST_REQ_TS = 0.0


class RateLimitError(RuntimeError):
    pass


def _throttle(min_interval: float = 1.0):
    global _LAST_REQ_TS
    now = time.monotonic()
    wait = min_interval - (now - _LAST_REQ_TS)
    if wait > 0:
        time.sleep(wait)
    _LAST_REQ_TS = time.monotonic()


def redact(x):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            if re.search(r'secret|credential|api_key|apikey|access_key|download_headers', k, re.I):
                out[k] = '[REDACTED]'
            elif re.search(r'(^|_)url$', k, re.I) and isinstance(v, str):
                out[k] = '[REDACTED_URL]' if v.startswith('http') else ('[BASE64_DATA]' if v.startswith('data:') else v)
            else:
                out[k] = redact(v)
        return out
    if isinstance(x, list):
        return [redact(i) for i in x]
    if isinstance(x, str):
        if x.startswith('data:'):
            return '[BASE64_DATA]'
        return re.sub(r'https?://\S+', '[REDACTED_URL]', x)
    return x


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def validate_video_wire(body: dict, expected_res: str | None = None):
    """Enforce hard Seedance 2.5 API constraints before spending money or hitting 400."""
    if expected_res and body.get('resolution') != expected_res:
        sys.exit(f'Wire resolution {body.get("resolution")} != expected {expected_res}')
    roles = {item.get('role') for item in body.get('content', []) if isinstance(item, dict) and item.get('role')}
    has_fl = bool(roles & {'first_frame', 'last_frame'})
    if has_fl and 'ratio' in body:
        sys.exit('CONTRACT ERROR: Do NOT pass "ratio" when using first_frame/last_frame (causes InvalidParameter.TaskTypeConstraint).')
    if has_fl and 'reference_audio' in roles:
        sys.exit('CONTRACT ERROR: Do NOT mix first_frame/last_frame with reference_audio in the same Seedance request.')


def _http_json(url: str, method: str = 'GET', body: dict | None = None, timeout: int = 120, max_retries: int = 3):
    key = os.environ.get('ARK_API_KEY', '').strip()
    if not key:
        sys.exit('ARK_API_KEY environment variable is required for --direct-ark / image / audio.')
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    headers = {'Authorization': f'Bearer {key}'}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    for attempt in range(1, max_retries + 1):
        _throttle(1.0)
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', 'replace')[:1200]
            if e.code == 429:
                raise RateLimitError(f'HTTP 429 rate-limited on {url} (limit ~1 req/s): {err_body}')
            if 500 <= e.code < 600 and attempt < max_retries:
                backoff = 2 ** attempt
                print(f'WARN HTTP {e.code} on {url}, retry {attempt}/{max_retries} in {backoff}s...', file=sys.stderr)
                time.sleep(backoff)
                continue
            sys.exit(f'HTTP {e.code} on {url}: {err_body}')
        except urllib.error.URLError as e:
            if attempt < max_retries:
                backoff = 2 ** attempt
                print(f'WARN network error ({e}), retry {attempt}/{max_retries} in {backoff}s...', file=sys.stderr)
                time.sleep(backoff)
                continue
            sys.exit(f'Network error on {url}: {e}')
    sys.exit(f'Exhausted retries on {url}')


def _download_atomic(url: str, dst: Path, timeout: int = 180):
    dst.parent.mkdir(parents=True, exist_ok=True)
    partial = dst.with_suffix(dst.suffix + '.tmp')
    with urllib.request.urlopen(url, timeout=timeout) as resp, partial.open('wb') as fp:
        shutil.copyfileobj(resp, fp)
    os.replace(partial, dst)


def arkcli(args, profile, skill):
    runner = Path(os.environ.get('APPDATA', '')) / 'npm/node_modules/@volcengine/ark-cli/scripts/run.js'
    base = [shutil.which('node'), str(runner)] if runner.exists() else [shutil.which('arkcli')]
    env = dict(os.environ, ARKCLI_NO_UPDATE_NOTIFIER='1', ARKCLI_CALLER_NAME='agent',
               ARKCLI_CALLER_TYPE='ai_agent', ARKCLI_SKILL_NAME=skill)
    done = subprocess.run([*base, *args, '--profile', profile, '--format', 'json'],
                          env=env, capture_output=True, timeout=120)
    try:
        value = json.loads(done.stdout.decode('utf-8-sig'))
    except ValueError:
        value = None
    return done.returncode, value, done.stderr.decode('utf8', 'replace')[:2500]


def submit(a, stem):
    wire = a.dir / f'{stem}_wire.json'
    guard = a.dir / f'{stem}_提交.json'
    if guard.exists():
        sys.exit(f'{guard.name} already exists. Poll the recorded task instead of creating another.')
    body = json.loads(wire.read_text(encoding='utf-8-sig'))
    validate_video_wire(body, a.resolution)

    if a.direct_ark:
        if a.dry_run:
            print(json.dumps({'stem': stem, 'mode': 'direct-ark', 'dry_run': 'ok', 'model': body.get('model'),
                              'duration': body.get('duration'), 'resolution': body.get('resolution')}, ensure_ascii=False))
            return
        write_json(guard, {'stage': 'creating', 'request': wire.name, 'mode': 'direct-ark'})
        created = _http_json(f'{ARK_BASE}/contents/generations/tasks', method='POST', body=body, timeout=60)
        receipt = {
            'stem': stem, 'id': created.get('id'), 'account_suffix': a.account_suffix, 'project': a.project,
            'model': body.get('model'), 'created_at': datetime.datetime.now().astimezone().isoformat(),
            'code': 0, 'response': redact(created),
        }
        write_json(guard, receipt)
        print(json.dumps(receipt, ensure_ascii=False)[:1500])
        return

    rc, who, err = arkcli(['auth', 'whoami'], a.profile, 'arkcli-auth')
    if rc or not str((who or {}).get('account_id', '')).endswith(a.account_suffix) or (who or {}).get('project_name') != a.project:
        sys.exit('ArkCLI identity does not match --account-suffix/--project. ' + err[:300])
    args = ['api', 'arkruntime.create_content_generation_task', '--params',
            json.dumps(body, ensure_ascii=False, separators=(',', ':'))]
    rc, preview, err = arkcli([*args, '--dry-run'], a.profile, 'arkcli-api-explorer')
    if rc or not (preview or {}).get('dry_run') or preview['steps'][0]['payload'] != body:
        sys.exit('dry-run did not echo the exact request: ' + err[:600])
    if a.dry_run:
        print(json.dumps({'stem': stem, 'dry_run': 'ok', 'network': preview['effects']['network']}, ensure_ascii=False))
        return
    write_json(guard, {'stage': 'creating', 'request': wire.name})
    rc, created, err = arkcli(args, a.profile, 'arkcli-api-explorer')
    receipt = {
        'stem': stem, 'id': (created or {}).get('id'), 'account_suffix': a.account_suffix, 'project': a.project,
        'created_at': datetime.datetime.now().astimezone().isoformat(),
        'code': rc, 'response': redact(created), 'diagnostic': redact(err),
    }
    write_json(guard, receipt)
    print(json.dumps(receipt, ensure_ascii=False)[:1500])


def poll(a, stem):
    guard_data = json.loads((a.dir / f'{stem}_提交.json').read_text(encoding='utf-8-sig'))
    task_id = guard_data.get('id') or (guard_data.get('response') or {}).get('id')
    if not task_id:
        sys.exit(f'No remote task id in {stem}_提交.json. Check Ark console before retrying with a new variant.')
    if a.direct_ark:
        job = _http_json(f'{ARK_BASE}/contents/generations/tasks/{task_id}', method='GET', timeout=30)
    else:
        rc, job, err = arkcli(['api', 'arkruntime.get_content_generation_task', '--params',
                               json.dumps({'id': task_id})], a.profile, 'arkcli-api-explorer')
        if not job:
            sys.exit(f'{rc} {err[:600]}')
    write_json(a.dir / f'{stem}_任务.json', redact(job))
    status = job.get('status')
    summary = {'stem': stem, 'task': task_id, 'status': status}
    if status == 'succeeded':
        tokens = (job.get('usage') or {}).get('completion_tokens', 0)
        summary.update(tokens=tokens, yuan_at_price=str(Decimal(tokens) * Decimal(a.price) / 1000))
        clip = a.dir / f'{stem}.mp4'
        if not clip.exists():
            _download_atomic(job['content']['video_url'], clip)
        summary['clip'] = clip.name
    print(json.dumps(summary, ensure_ascii=False))


def cmd_image(a):
    img_p = a.dir / f'{a.stem}.jpg'
    resp_p = a.dir / f'{a.stem}_resp.json'
    if resp_p.exists() and img_p.exists() and not a.overwrite:
        sys.exit(f'{img_p.name} already exists (use --overwrite or new stem).')
    prompt = a.prompt_file.read_text(encoding='utf-8-sig').strip() if a.prompt_file else a.prompt
    body = {
        'model': a.model,
        'prompt': prompt,
        'size': a.size,
        'watermark': False,
        'response_format': 'url',
    }
    if a.image:
        mime = 'image/png' if a.image.suffix.lower() == '.png' else 'image/jpeg'
        body['image'] = f'data:{mime};base64,' + base64.b64encode(a.image.read_bytes()).decode('ascii')
    if a.dry_run:
        print(json.dumps({'stem': a.stem, 'dry_run': 'ok', 'model': a.model, 'size': a.size, 'has_image': bool(a.image)}, ensure_ascii=False))
        return
    res = _http_json(f'{ARK_BASE}/images/generations', method='POST', body=body, timeout=120)
    write_json(resp_p, redact(res))
    _download_atomic(res['data'][0]['url'], img_p)
    print(json.dumps({'stem': a.stem, 'file': str(img_p), 'usage': res.get('usage'), 'size': res['data'][0].get('size')}, ensure_ascii=False))


def cmd_audio(a):
    wav_p = a.dir / f'{a.stem}.wav'
    resp_p = a.dir / f'{a.stem}_resp.json'
    if resp_p.exists() and wav_p.exists() and not a.overwrite:
        sys.exit(f'{wav_p.name} already exists (use --overwrite or new stem).')
    prompt = a.prompt_file.read_text(encoding='utf-8-sig').strip() if a.prompt_file else a.prompt
    content = [{'type': 'text', 'text': prompt}]
    if a.ref_audio:
        b64 = base64.b64encode(a.ref_audio.read_bytes()).decode('ascii')
        mime = 'audio/mpeg' if a.ref_audio.suffix.lower() == '.mp3' else 'audio/wav'
        content.append({'type': 'audio_url', 'audio_url': {'url': f'data:{mime};base64,{b64}'}})
    body = {'model': a.model, 'content': content}
    if a.dry_run:
        print(json.dumps({'stem': a.stem, 'dry_run': 'ok', 'model': a.model, 'has_ref_audio': bool(a.ref_audio)}, ensure_ascii=False))
        return
    res = _http_json(f'{ARK_BASE}/contents/generations', method='POST', body=body, timeout=120)
    write_json(resp_p, redact(res))
    raw_p = a.dir / f'{a.stem}_raw.audio'
    _download_atomic(res['content']['audios'][0]['url'], raw_p)
    subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-i', str(raw_p), '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s24le', str(wav_p)])
    raw_p.unlink(missing_ok=True)
    print(json.dumps({'stem': a.stem, 'file': str(wav_p), 'id': res.get('id'), 'usage': res.get('usage')}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='action', required=True)

    for act in ('submit', 'poll'):
        sp = sub.add_parser(act)
        sp.add_argument('stems', nargs='+', help='<shot>_<variant>, e.g. WH06bc_35A')
        sp.add_argument('--dir', type=Path, required=True)
        sp.add_argument('--profile', default='platform_cn-beijing_default')
        sp.add_argument('--account-suffix', help='required for submit')
        sp.add_argument('--project', default='default')
        sp.add_argument('--resolution', default='720p')
        sp.add_argument('--price', default='0.046')
        sp.add_argument('--dry-run', action='store_true')
        sp.add_argument('--direct-ark', action='store_true', help='call Ark REST directly using ARK_API_KEY with rate-limiting')

    p_img = sub.add_parser('image', help='Seedream 5.5 2K image generation / pixel-locked editing')
    p_img.add_argument('stem')
    p_img.add_argument('--dir', type=Path, required=True)
    p_img.add_argument('--model', default='doubao-seedream-5-5-261028')
    p_img.add_argument('--size', default='2560x1440')
    p_img.add_argument('--image', type=Path, help='optional base image for pixel-locked editing')
    p_img.add_argument('--prompt', default='')
    p_img.add_argument('--prompt-file', type=Path)
    p_img.add_argument('--dry-run', action='store_true')
    p_img.add_argument('--overwrite', action='store_true')

    p_aud = sub.add_parser('audio', help='Seed Audio 1.5 studio voice generation (48kHz mono PCM_24)')
    p_aud.add_argument('stem')
    p_aud.add_argument('--dir', type=Path, required=True)
    p_aud.add_argument('--model', default='doubao-seed-audio-1-5-261128')
    p_aud.add_argument('--ref-audio', type=Path, help='optional reference audio for voice cloning (avoid 2nd-gen bright female cloning!)')
    p_aud.add_argument('--prompt', default='')
    p_aud.add_argument('--prompt-file', type=Path)
    p_aud.add_argument('--dry-run', action='store_true')
    p_aud.add_argument('--overwrite', action='store_true')

    a = p.parse_args()
    if a.action == 'submit':
        if not a.account_suffix:
            p.error('--account-suffix is required for submit')
        for stem in a.stems:
            submit(a, stem)
    elif a.action == 'poll':
        for stem in a.stems:
            poll(a, stem)
    elif a.action == 'image':
        cmd_image(a)
    elif a.action == 'audio':
        cmd_audio(a)


if __name__ == '__main__':
    main()
