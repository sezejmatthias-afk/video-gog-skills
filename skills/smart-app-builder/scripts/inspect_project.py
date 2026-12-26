"""Give bounded, read-only file-name hints before retrofitting an application."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import stat

SKIP = {
    "node_modules", "vendor", "dist", "out", "build", "bin", "obj", "target",
    "coverage", "__pycache__", "venv", "env", "secrets", "credentials", "logs",
    "data", "database", "databases", "userdata", "private", "backups", "uploads",
}
RISK = re.compile(r"(?:^|[-_.])(?:token|secret|credentials?|passwd|password|private|api[-_]?key|pem|key)(?:[-_.]|$)", re.I)
RULES = {
    "entry": r"^(?:main|index|app|server|run_service|start|launcher|manage|program|mainactivity|application)(?:[-.]\w+)*\.(?:html|tsx?|jsx?|[cm]js|py|rs|go|cs|java|kt|swift|cmd|ps1|sh|exe)$",
    "stack": r"^(?:package\.json|pyproject\.toml|requirements.*\.txt|go\.mod|cargo\.toml|tauri\.conf\.json|electron-builder\.ya?ml|pom\.xml|.*\.csproj|build\.gradle(?:\.kts)?|pubspec\.yaml|cmakelists\.txt|package\.swift)$",
    "project_notes": r"^(?:readme|agents|handoff|contributing)(?:[.-].*)?$",
    "manual": r"(?:manual|usage-guide|user-guide|help|使用说明|用户手册).*\.(?:html?|md|tsx?|jsx?|vue|svelte|pdf)$",
    "interfaces": r"(?:^|[/_.-])(?:mcp|cli|api|routes?|openapi|capabilities|tools?)(?:[/_.-]|$)",
    "models": r"(?:^|[/_.-])(?:providers?|adapters?|models?|llm|inference|mock)(?:[/_.-]|$)",
    "storage": r"(?:^|[/_.-])(?:store|storage|repositories|persistence|db|migrations?|schema|backup)(?:[/_.-]|$)",
    "tests": r"(?:^|[/_.-])(?:tests?|spec|e2e|selfcheck|fixtures?)(?:[/_.-]|$)",
}


def inspect(root, depth=4, limit=3000, examples=5):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("expected a project directory")
    result = {name: [] for name in RULES}
    todo = deque([(root, 0)])
    examined = skipped = 0
    truncated = False
    while todo:
        current, level = todo.popleft()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if examined >= limit:
                        truncated = True
                        todo.clear()
                        break
                    examined += 1
                    name = entry.name.lower()
                    if name.startswith(".") or name in SKIP or RISK.search(name):
                        continue
                    try:
                        meta = entry.stat(follow_symlinks=False)
                    except OSError:
                        skipped += 1
                        continue
                    if stat.S_ISLNK(meta.st_mode) or getattr(meta, "st_file_attributes", 0) & 0x400:
                        continue
                    path = Path(entry.path)
                    if stat.S_ISDIR(meta.st_mode):
                        if level < depth:
                            todo.append((path, level + 1))
                        else:
                            truncated = True
                        continue
                    if not stat.S_ISREG(meta.st_mode):
                        continue
                    relative = path.relative_to(root).as_posix()
                    for group, pattern in RULES.items():
                        subject = name if group in ("entry", "stack", "project_notes", "manual") else relative.lower()
                        if len(result[group]) < examples and re.search(pattern, subject):
                            result[group].append(relative)
        except OSError:
            skipped += 1
    return {"mode": "filenames-only", "examined": examined, "truncated": truncated,
            "unreadable": skipped, "hints": {k: sorted(v) for k, v in result.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--limit", type=int, default=3000)
    options = parser.parse_args()
    if options.depth < 0 or options.limit < 1:
        parser.error("depth must be >= 0 and limit must be >= 1")
    try:
        print(json.dumps(inspect(options.root, options.depth, options.limit), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
