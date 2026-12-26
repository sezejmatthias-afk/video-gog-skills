"""Offline release check. Reads a ZIP or staged tree without extracting or launching it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata
import zipfile
import zlib

MIB = 1024 * 1024
MAX_ENTRIES = 50000
HEXDIGEST = re.compile(r"[0-9a-fA-F]{64}")
PRIVATE = {".git", ".venv", "__pycache__", ".ssh", ".aws", "userdata", "cookies",
           "login data", "local storage", "indexeddb", "credentials.json", "secrets.json"}
REVIEW = {".onnx", ".gguf", ".safetensors", ".pt", ".pth", ".mp3", ".wav", ".m4a",
          ".ogg", ".flac", ".mp4", ".mov", ".webm", ".sqlite", ".sqlite3", ".db"}
TEXT = {".txt", ".html", ".htm", ".js", ".ts", ".mjs", ".cjs", ".css", ".md", ".py", ".xml",
        ".json", ".yaml", ".yml", ".ini", ".toml", ".cfg", ".conf", ".sh", ".env",
        ".csv", ".ps1", ".cmd", ".bat", ".map", ".pem", ".svg", ".config", ".properties"}
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]{1,24} )?PRIVATE KEY-----\s{1,32}(?:[A-Za-z0-9+/]{24,}|Proc-Type:)|"
    rb"(?<![\w-])(?:sk-(?:[a-z0-9]{20,}|(?=[a-z0-9_-]{0,180}[0-9])[a-z0-9_-]{20,})|AKID[a-z0-9]{18,})(?![\w-])|"
    rb"\bbearer[ \t]+[A-Za-z0-9._~-]{24,}|"
    rb"""\b(?:api[_-]?key|access[_-]?token)["']?\s{0,16}[:=]\s{0,16}["'][^\r\n"']{12,}["']|"""
    rb"""\b(?:client[_-]?secret|password)["']?\s{0,16}[:=]\s{0,16}["'][^\r\n"']{20,}["']""", re.I)
CONFIG = {".json", ".ini", ".toml", ".properties", ".conf", ".cfg", ".xml", ".yml", ".yaml", ".config"}
ASSIGNMENT = re.compile(
    rb"""\b(?:client[_-]?secret|password|api[_-]?key|access[_-]?token)["']?\s{0,16}[:=]\s{0,16}["']?[^\s,"'<>]{6,}""", re.I)
EMBEDDED = re.compile(rb"data:(?:audio|video)/[a-z0-9.+-]{1,60}(?:;[^,\r\n]{0,80})?;base64,(?:[ \t\r\n]{0,8}[a-z0-9+/]){4}", re.I)
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.I)


class Finding(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Finding(reason)


def relative(name):
    require(isinstance(name, str) and 0 < len(name) <= 4096, "无效的相对路径")
    require(not re.search(r'[\\:\x00-\x1f<>"|?*]', name), "非标准或不安全的跨平台路径")
    parts = name.split("/")
    require(all(p and not p.endswith((" ", ".")) and not DEVICE.match(p) for p in parts),
            "路径包含绝对定位、空段、上级目录或设备名")
    return name


def digest(value):
    require(isinstance(value, str) and HEXDIGEST.fullmatch(value), "需要 64 位 SHA-256 十六进制摘要")
    return value.lower()


def object_pairs(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, "清单出现重复字段")
        obj[k] = v
    return obj


def manifest(path):
    require(path.stat().st_size <= 32 * MIB, "清单过大")
    data = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=object_pairs)
    require(isinstance(data, dict) and isinstance(data.get("files"), dict) and data["files"],
            "需要非空的 files 文件摘要映射")
    files = {relative(k): digest(v) for k, v in data["files"].items()}
    require(data.get("file_count", len(files)) == len(files), "清单文件数不符")
    return files


def pins(values):
    pairs = []
    for spec in values:
        name, _, sha = spec.rpartition("=")
        pairs.append((relative(name), digest(sha)))
    return object_pairs(pairs)


def ordinary(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400),
            "不跟随符号链接或重解析点")
    require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), "不支持特殊文件")
    return info


def tree(root):
    pending = [root]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for item in entries:
                path = Path(item.path)
                info = ordinary(path)
                name = relative(path.relative_to(root).as_posix())
                if stat.S_ISDIR(info.st_mode):
                    yield name, 0, None
                    pending.append(path)
                else:
                    yield name, info.st_size, path.open


def archive(z, prefix):
    require(len(z.infolist()) <= MAX_ENTRIES, "ZIP 条目数超限")
    base = relative(prefix) + "/" if prefix else ""
    for item in z.infolist():
        require(not item.flag_bits & 1, "不检查加密 ZIP")
        require(item.orig_filename == item.filename, "ZIP 文件名含截断字符或反斜杠")
        mode = item.external_attr >> 16
        kind = stat.S_IFMT(mode)
        require(kind in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                and not (item.external_attr & 0x400), "ZIP 包含链接或特殊条目")
        name = item.filename
        require(name.startswith(base), "ZIP 含约定顶层目录以外的条目")
        if item.is_dir():
            require(not item.file_size, "目录条目含数据")
            if name != base:
                yield relative(name[len(base):-1]), 0, None
        else:
            yield relative(name[len(base):]), item.file_size, lambda _: z.open(item, "r")


def reserve(name, directory, seen, folders, files):
    # Use Windows-compatible names even when the check runs on another OS.
    key = unicodedata.normalize("NFC", name).casefold()
    require(key not in seen, "重复文件名、大小写或 Unicode 归一化冲突")
    seen.add(key)
    parts = key.split("/")
    require(len(parts) <= 100, "目录嵌套过深")
    for i in range(1, len(parts)):
        parent = "/".join(parts[:i])
        require(parent not in files, "文件与目录路径冲突")
        folders.add(parent)
    if directory:
        folders.add(key)
    else:
        require(key not in folders, "文件与目录路径冲突")
        files.add(key)


def inspect(entries, limit, reviewed, show_paths, used, issues, scope):
    result, seen, folders, files = {}, set(), set(), set()
    total = 0
    home = str(Path.home())
    homes = {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}
    needles = [s.encode("utf-8").lower() for s in homes if len(s) > 4]
    for i, (name, size, opener) in enumerate(entries, 1):
        require(i <= MAX_ENTRIES and 0 <= size <= limit - total, "检查规模超限")
        reserve(name, opener is None, seen, folders, files)
        parts = name.casefold().split("/")
        leaf = parts[-1]
        label = scope + " " + (json.dumps(name, ensure_ascii=False) if show_paths else f"条目 {i}")
        if (PRIVATE.intersection(parts) or leaf == ".env" or leaf.startswith(".env.")
                or leaf.endswith((".log", ".key", ".pfx", ".p12", ".db-wal", ".sqlite-wal"))):
            issues.append("疑似私人状态或凭据文件，" + label)
        if opener is None:
            continue
        suffix = Path(leaf).suffix
        review = "模型、媒体或数据库" if suffix in REVIEW else ""
        flags = set()
        h = hashlib.sha256()
        length = 0
        tail = b""
        with opener("rb") as f:
            while True:
                buf = f.read(256 * 1024)
                if not buf:
                    break
                length += len(buf)
                require(length <= size, "实际长度超出声明")
                h.update(buf)
                if suffix in TEXT:
                    raw = tail + buf.replace(b"\x00", b"")
                    lower = raw.lower()
                    if any(n in lower for n in needles):
                        flags.add("当前账户的主目录路径")
                    if SECRET.search(raw) or (suffix in CONFIG and ASSIGNMENT.search(raw)):
                        flags.add("疑似凭据内容")
                    if EMBEDDED.search(raw):
                        review = "内嵌音频或视频"
                    tail = raw[-1024:]
        require(length == size, "读取长度与文件声明不一致")
        total += length
        actual = h.hexdigest()
        if name in reviewed:
            used.add(name)
            if reviewed[name] != actual:
                flags.add("核准资源摘要不符")
        elif review:
            flags.add("需人工核准" + review)
        if flags:
            issues.append("、".join(sorted(flags)) + "，" + label)
        result[name] = actual
    require(result, "未找到有效载荷文件")
    return result


def compare(expected, actual, scope, issues):
    missing = len(expected.keys() - actual.keys())
    extra = len(actual.keys() - expected.keys())
    changed = sum(actual[k] != expected[k] for k in expected.keys() & actual.keys())
    if missing or extra or changed:
        issues.append(f"{scope}不一致，缺少 {missing}，多出 {extra}，内容变化 {changed}")
        return False
    return True


def run(args):
    require(args.limit_mib > 0, "检查上限必须大于零")
    issues = []
    manifest_match = installed_match = None
    limit = args.limit_mib * MIB
    allow, used = pins(args.reviewed_asset), set()
    extra = pins(args.installed_extra)
    require(args.installed or not extra, "安装差异需要配合 --installed 使用")
    metadata = ordinary(args.payload)
    if stat.S_ISDIR(metadata.st_mode):
        require(not args.prefix and not args.sha256, "目录不接受 ZIP 的前缀或摘要")
        base = inspect(tree(args.payload), limit, allow, args.show_paths, used, issues, "基础包")
    else:
        with args.payload.open("rb") as fh:
            if args.sha256:
                h = hashlib.sha256()
                for data in iter(lambda: fh.read(MIB), b""):
                    h.update(data)
                require(digest(args.sha256) == h.hexdigest(), "ZIP 整包摘要不符")
                fh.seek(0)
            with zipfile.ZipFile(fh) as z:
                base = inspect(archive(z, args.prefix), limit, allow, args.show_paths, used, issues, "基础包")
    if args.manifest:
        manifest_match = compare(manifest(args.manifest), base, "可信清单与基础包", issues)
    if args.installed:
        require(stat.S_ISDIR(ordinary(args.installed).st_mode), "需指定安装后的程序目录")
        require(not extra.keys() & base.keys(), "安装版附加项不可覆盖基础包文件")
        installed = inspect(tree(args.installed), limit, allow, args.show_paths, used, issues, "安装版")
        installed_match = compare({**base, **extra}, installed, "安装内容与基础包", issues)
    if allow.keys() != used:
        issues.append("发现已失效的核准资源路径")
    return {"ok": not issues, "issue_count": len(issues), "findings": issues[:12],
            "manifest_match": manifest_match, "installed_match": installed_match,
            "files": len(base), "manifest_checked": bool(args.manifest),
            "zip_sha256_checked": bool(args.sha256), "installed_checked": bool(args.installed),
            "reviewed_assets": len(used), "installed_extras": len(extra)}


def main(argv=None):
    p = argparse.ArgumentParser(description="离线检查桌面 ZIP 或干净暂存目录，不解压、不启动、不修改任何文件。")
    p.add_argument("payload", type=Path)
    p.add_argument("--prefix", default="", help="ZIP 包内唯一根目录名，不带末尾斜线")
    p.add_argument("--manifest", type=Path, help="已审核的 JSON 文件清单")
    p.add_argument("--sha256", help="预期 ZIP 摘要")
    p.add_argument("--installed", type=Path, help="隔离安装后的程序文件目录")
    p.add_argument("--installed-extra", action="append", default=[], metavar="PATH=SHA256")
    p.add_argument("--reviewed-asset", action="append", default=[], metavar="PATH=SHA256")
    p.add_argument("--limit-mib", type=int, default=4096)
    p.add_argument("--show-paths", action="store_true", help="只在可信本地终端显示问题条目的相对路径")
    args = p.parse_args(argv)
    try:
        result = run(args)
    except Finding as exc:
        print("检查未通过，" + str(exc), file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile, EOFError, OverflowError, zlib.error) as exc:
        print("文件读取或格式检查失败，" + type(exc).__name__, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False), file=sys.stdout if result["ok"] else sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
