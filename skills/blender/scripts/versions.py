"""Find a single saved version family. Print a plan, never change any files."""
import argparse
from pathlib import Path
import hashlib
import json
import re

VERSION = re.compile(r"(?i)^(.*?)(?:[._ -]v(\d+))?$")


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def family(path):
    m = VERSION.fullmatch(path.stem)
    return m[1], int(m[2] or 0)


def plan(path, prefix=None):
    """An explicit file always wins. A directory must identify exactly one family."""
    path = Path(path).resolve(strict=True)
    folder = path if path.is_dir() else path.parent
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == '.blend'
             and not p.name.startswith(('.', '~')) and not p.stem.lower().endswith(('.tmp', '.autosave'))]
    if path.is_file():
        if path not in files or prefix:
            raise ValueError('Use one saved .blend or a directory plus --family')
        prefix = family(path)[0]
    groups = sorted({family(p)[0] for p in files})
    if not prefix and len(groups) == 1:
        prefix = groups[0]
    candidates = sorted([p for p in files if prefix and family(p)[0].casefold() == prefix.casefold()],
                        key=lambda p: (p.stat().st_mtime_ns, family(p)[1]), reverse=True)
    if not candidates:
        raise ValueError('Choose one exact file or --family from ' + json.dumps(groups, ensure_ascii=False))
    if path.is_dir() and len(candidates)>1 and candidates[0].stat().st_mtime_ns == candidates[1].stat().st_mtime_ns and family(candidates[0])[1] == family(candidates[1])[1]:
        raise ValueError('Ambiguous versions: select the exact .blend')
    src = path if path.is_file() else candidates[0]
    index = max(family(p)[1] for p in candidates) + 1
    names = [p.name.casefold() for p in folder.iterdir()]
    while True:
        proposed = f"{family(src)[0]}_v{index:03d}"
        if not any(n.startswith((proposed.casefold()+'.', proposed.casefold()+'_')) for n in names):
            break
        index += 1
    return {'source':str(src), 'sha256':sha256(src), 'next':str(folder/(proposed+'.blend')),
            'family':family(src)[0], 'by_mtime':[p.name for p in candidates],
            'highest_revision':max(candidates, key=lambda p:family(p)[1]).name,
            'explicit':path.is_file()}


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('path')
    cli.add_argument('--family')
    args=cli.parse_args()
    try:
        print(json.dumps(plan(args.path,args.family),ensure_ascii=False,indent=2))
    except (ValueError, OSError) as error:
        cli.error(str(error))
