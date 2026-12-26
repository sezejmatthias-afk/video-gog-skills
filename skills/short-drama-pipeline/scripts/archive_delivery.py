"""Automated Stage 8 compliance archiver, Excel acceptance top-sheet updater, and leak-free ZIP packager (short-drama-pipeline v4.0).

Verifies all 4-5 QC JSON reports in <dir>/QC报告/, compiles a stage receipt CSV from all
Ark receipt JSONs, optionally prepends a formatted sheet to the master acceptance Excel workbook,
and creates <dir>/随片授权与凭据.zip while asserting leak_count == 0 (no signed URLs or API keys).
"""
import argparse, csv, datetime, json, re, sys, zipfile
from pathlib import Path

SECRET_RE = re.compile(r'(https?://\S+|ARK_API_KEY|AKLT[A-Za-z0-9]+|sk-[A-Za-z0-9]{16,})', re.I)


def redact_text(txt: str) -> str:
    txt = re.sub(r'https?://[^\s"\'<>]+', '[REDACTED_SIGNED_URL]', txt)
    txt = re.sub(r'(ARK_API_KEY|AKLT[A-Za-z0-9_-]+|sk-[A-Za-z0-9_-]{16,})', '[REDACTED_SECRET]', txt, flags=re.I)
    return txt


def verify_qc(qc_dir: Path) -> dict:
    cm = json.loads((qc_dir / '01_check_master.json').read_text(encoding='utf-8-sig'))
    lb = json.loads((qc_dir / '02_label_qc.json').read_text(encoding='utf-8-sig'))
    sm = json.loads((qc_dir / '03_seams_qc.json').read_text(encoding='utf-8-sig'))
    asr = json.loads((qc_dir / '04_blind_asr_qc.json').read_text(encoding='utf-8-sig'))
    cm_ok = all(cm.get('checks', {}).values())
    lb_ok = bool(lb.get('pass')) and bool(lb.get('label_exited'))
    sm_ok = bool(sm.get('pass')) and sm.get('flagged_count', 1) == 0
    asr_ok = bool(asr.get('pass')) and not asr.get('low_recall_lines')
    spd_p = qc_dir / '05_speed_audit.json'
    spd_ok = True
    if spd_p.exists():
        spd = json.loads(spd_p.read_text(encoding='utf-8-sig'))
        spd_ok = bool(spd.get('pass'))
    if not (cm_ok and lb_ok and sm_ok and asr_ok and spd_ok):
        sys.exit(f'QC GATE FAILED: check_master={cm_ok} label={lb_ok} seams={sm_ok} blind_asr={asr_ok} speed_audit={spd_ok}')
    return {
        'check_master': f'{sum(cm["checks"].values())}/{len(cm["checks"])} PASS',
        'label': f'{lb.get("min_measured_px")}px PASS (after_bright_px={lb.get("after_bright_px")})',
        'seams': f'{sm.get("total_seams")}/{sm.get("total_seams")} PASS (flagged=0)',
        'blind_asr': f'{asr.get("dialogue_lines_checked")}/{asr.get("dialogue_lines_checked")} PASS',
        'speed_audit': 'PASS' if spd_p.exists() else 'N/A',
    }


def collect_receipts(ver_dir: Path, account_suffix: str) -> list[dict]:
    rows = []
    buckets = [
        ('关键帧', '2K图像_Seedream', '*_resp.json'),
        ('真实试片', '视频试片_Seedance', '*_resp.json'),
        ('真实试片', '视频试片_Seedance', '*_任务.json'),
        ('实拍同期声', '实拍同期声_Seedance', '*_resp.json'),
        ('原始配音', '棚录干声_SeedAudio', '*_resp.json'),
    ]
    seen = set()
    for sub, kind, pat in buckets:
        d = ver_dir / sub
        if not d.exists():
            continue
        for rp in sorted(d.glob(pat)):
            if rp in seen:
                continue
            seen.add(rp)
            rd = json.loads(rp.read_text(encoding='utf-8-sig'))
            usage = rd.get('usage') or {}
            metric = (
                f"total_tokens={usage.get('total_tokens') or usage.get('completion_tokens')}"
                if ('total_tokens' in usage or 'completion_tokens' in usage)
                else f"duration_ms={usage.get('duration_ms', 0)}"
            )
            stem = rp.name.replace('_resp.json', '').replace('_任务.json', '')
            rows.append({
                'type': kind, 'stem': stem, 'account_suffix': account_suffix,
                'model': rd.get('model', ''), 'task_id': str(rd.get('id', '')),
                'status': rd.get('status', 'succeeded'), 'usage_metric': metric,
                'created_at': str(rd.get('created_at', rd.get('created', ''))),
            })
    return rows


def update_excel(xlsx_p: Path, sheet_name: str, plan_p: Path, account_suffix: str):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    plan = json.loads(plan_p.read_text(encoding='utf-8-sig'))
    wb = openpyxl.load_workbook(xlsx_p) if xlsx_p.exists() else openpyxl.Workbook()
    if sheet_name in wb.sheetnames:
        del wb[sheet_name]
    ws = wb.create_sheet(sheet_name, 0)
    headers = ['镜头号', '时间段(秒)', '帧范围', '素材文件', '转场效果', '交付状态']
    ws.append(headers)
    fill_hdr = PatternFill('solid', fgColor='1F3864')
    font_hdr = Font(color='FFFFFF', bold=True)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(1, c)
        cell.fill, cell.font = fill_hdr, font_hdr
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for s in plan:
        ws.append([
            s.get('shot', ''),
            f"{s['in'] / 30:.2f}–{s['out'] / 30:.2f}",
            f"{s['in']}–{s['out']}",
            Path(s['path']).name if s.get('path') else '黑场落版',
            s.get('effect') or '同场干净硬切',
            f'全商用(尾号{account_suffix})｜QC全绿',
        ])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical='center', wrap_text=True)
    for idx, w in enumerate([46, 14, 12, 28, 24, 30], 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w
    wb.save(xlsx_p)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--version', required=True, help='version label, e.g. v36')
    p.add_argument('--dir', type=Path, required=True, help='version delivery directory')
    p.add_argument('--account-suffix', required=True, help='commercial account suffix, e.g. 4539')
    p.add_argument('--excel', type=Path, help='optional master acceptance Excel to update with top sheet')
    p.add_argument('--upstream-zip', type=Path, help='optional previous version compliance ZIP to chain')
    p.add_argument('--skip-qc', action='store_true', help='skip QC JSON assertion (only for partial test runs)')
    a = p.parse_args()

    qc_dir = a.dir / 'QC报告'
    qc_summary = verify_qc(qc_dir) if not a.skip_qc else {'status': 'skipped'}

    rows = collect_receipts(a.dir, a.account_suffix)
    csv_p = a.dir / f'{a.version}_阶段商用回执.csv'
    if rows:
        with csv_p.open('w', encoding='utf-8-sig', newline='') as fp:
            w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    plan_p = a.dir / '逐镜剪辑工程.json'
    if a.excel and plan_p.exists():
        update_excel(a.excel, f'{a.version}电影艺术终版', plan_p, a.account_suffix)

    pack_list = []
    for name in (f'{a.version}电影艺术终版交付说明.md', csv_p.name, '逐镜剪辑工程.json', '成片字幕.ass', '台词精确落点.json'):
        fp = a.dir / name
        if fp.exists():
            pack_list.append((fp, name, False))
    if qc_dir.exists():
        for qf in sorted(qc_dir.glob('*.json')):
            pack_list.append((qf, f'QC报告/{qf.name}', False))
    for sub in ('关键帧', '真实试片', '实拍同期声', '原始配音'):
        sd = a.dir / sub
        if sd.exists():
            for jf in sorted(sd.glob('*.json')):
                pack_list.append((jf, f'{a.version}_{sub}回执/{jf.name}', True))
    if a.upstream_zip and a.upstream_zip.exists():
        pack_list.append((a.upstream_zip, f'上游凭据包/{a.upstream_zip.name}', False))

    zip_p = a.dir / '随片授权与凭据.zip'
    leaks = []
    with zipfile.ZipFile(zip_p, 'w', zipfile.ZIP_DEFLATED) as zf:
        for src, arc, do_redact in pack_list:
            if src.suffix.lower() in ('.json', '.md', '.ass', '.csv', '.txt'):
                raw = src.read_text(encoding='utf-8', errors='ignore')
                content = redact_text(raw) if do_redact else raw
                hits = SECRET_RE.findall(content)
                if hits:
                    leaks.append((arc, hits[:3]))
                zf.writestr(arc, content.encode('utf-8'))
            else:
                zf.write(src, arc)

    out = {
        'version': a.version, 'zip': str(zip_p), 'zip_bytes': zip_p.stat().st_size,
        'files_packed': len(pack_list), 'receipts_logged': len(rows),
        'qc_summary': qc_summary, 'leak_count': len(leaks),
        'timestamp': datetime.datetime.now().astimezone().isoformat(),
    }
    print(json.dumps(out, ensure_ascii=False))
    if leaks:
        sys.exit(f'REDACTION LEAK DETECTED: {leaks}')


if __name__ == '__main__':
    main()
