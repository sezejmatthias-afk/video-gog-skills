"""Cross-check a scoped capability manifest, optional test observations and one HTML guide."""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path, PureWindowsPath
import re
import sys
from urllib.parse import unquote, urlsplit


def label(value):
    return isinstance(value, str) and bool(value.strip()) and value.strip() == value


def labels(value):
    return (isinstance(value, list) and bool(value) and all(map(label, value))
            and len(set(value)) == len(value))


def mapping(value):
    return isinstance(value, dict) and all(label(k) and label(v) for k, v in value.items())


class Guide(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.anchors, self.actions = set(), set(), set()
        self.resources, self.errors = [], []
        self.chapters, self.sections, self.links = [], [], set()

    def handle_endtag(self, tag):
        if tag == "section" and self.sections:
            self.sections.pop()

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        line = self.getpos()[0]
        if "id" in a:
            if not label(a["id"]) or a["id"] in self.ids:
                self.errors.append(f"说明第 {line} 行的 id 为空或重复")
            self.ids.add(a["id"])
        if tag == "section":
            if not self.sections:
                self.chapters.append(a.get("id"))
            self.sections.append(a.get("id"))
        targets = [v for k, v in attrs if k in ("data-open", "data-guide-action")]
        if targets:
            if len(targets) != 1 or not label(targets[0]):
                self.errors.append(f"说明第 {line} 行的导航标识为空或有歧义")
            else:
                self.actions.add(targets[0])
                self.links.update((chapter, targets[0]) for chapter in self.sections)
        href = a.get("href", "").strip()
        if href.startswith("#") and len(href) > 1:
            self.anchors.add(unquote(href[1:]))
        if re.match(r"(?i)(?:javascript|vbscript):", href):
            self.errors.append(f"说明第 {line} 行使用脚本链接")
        if tag == "img" and "alt" not in a:
            self.errors.append(f"说明第 {line} 行图片缺少 alt")
        if "src" in a or tag in ("link", "img"):
            src = (href if tag == "link" else a.get("src", "")).strip()
            if tag == "link" and not set(a.get("rel", "").lower().split()) & {"stylesheet", "icon", "preload"}:
                return
            if tag == "img" and src.lower().startswith("data:image/"):
                return
            try:
                uri = urlsplit(src)
                path = unquote(uri.path)
                if not path or uri.netloc or uri.scheme or PureWindowsPath(path).anchor:
                    raise ValueError
                self.resources.append((path, line))
            except ValueError:
                self.errors.append(f"说明第 {line} 行资源需使用离线相对路径")


def audit(manifest, observed=None, manual=None, strict=False, guide_dir=None):
    errors, expected, tests, chapters = [], {}, set(), set()
    if (not isinstance(manifest, dict) or type(manifest.get("schema")) is not int
            or manifest["schema"] != 1 or not isinstance(manifest.get("actions"), list)
            or not manifest["actions"]):
        return ["需要 schema 1 和非空 actions 列表"]
    setup = manifest.get("setup_chapter")
    if "setup_chapter" in manifest and not label(setup):
        errors.append("setup_chapter 需要有效的配置章节 ID")
        setup = None
    seen, navigation, required_links = set(), set(), set()
    private_actions = set()
    for i, action in enumerate(manifest["actions"], 1):
        ref = f"动作 {i}"
        if not isinstance(action, dict) or not label(action.get("id")):
            errors.append(f"{ref} 缺少有效 id")
            continue
        key = action["id"]
        if key in seen:
            errors.append(f"{ref} 的 id 重复")
            continue
        seen.add(key)
        for name in ("title", "scope", "approval"):
            if not label(action.get(name)):
                errors.append(f"{ref} 缺少 {name}")
        for name in ("input", "output"):
            if not mapping(action.get(name)):
                errors.append(f"{ref} 的 {name} 需要字段和类型映射")
        for name in ("effects", "surfaces", "tests"):
            if not labels(action.get(name)):
                errors.append(f"{ref} 的 {name} 需要非空且不重复的字符串列表")
        if labels(action.get("tests")):
            tests.update(action["tests"])
        if not labels(action.get("surfaces")):
            continue
        surfaces = action["surfaces"]
        # Declared reveal/copy actions are local gestures. A manual link may
        # navigate to the service card, never perform the action itself.
        if labels(action.get("effects")) and "credential_reveal" in action["effects"]:
            private_actions.add(key)
            if surfaces != ["gui"] or action.get("approval") != "user_gesture":
                errors.append(f"{ref} 的密钥查看或复制仅可由本人在 GUI 主动触发")
            if not label(action.get("guide_link")):
                errors.append(f"{ref} 必须提供只定位设置页的 guide_link")
        excluded = action.get("excluded", {})
        if not mapping(excluded) or set(surfaces).intersection(excluded):
            errors.append(f"{ref} 的 excluded 缺少理由或与开放入口冲突")
        if "gui" in surfaces or "manual" in action:
            if not label(action.get("manual")):
                errors.append(f"{ref} 缺少说明章节 manual")
            else:
                chapters.add(action["manual"])
        # Old manifests register navigation by the GUI action ID. A named link
        # additionally requires a jump inside the action's own guide chapter.
        if "guide_link" in action:
            target = action["guide_link"]
            if "gui" not in surfaces or not label(target):
                errors.append(f"{ref} 的 guide_link 必须是界面入口的导航 ID")
            elif label(action.get("manual")):
                navigation.add(target)
                required_links.add((action["manual"], target))
        elif "gui" in surfaces:
            navigation.add(key)
        for surface in surfaces:
            expected[(surface, key)] = action
    if private_actions & navigation:
        errors.append("说明导航不能直接触发查看或复制密钥")
    if observed is None:
        if strict:
            errors.append("严格模式需要实际观测 --observed")
    elif not isinstance(observed, dict) or not isinstance(observed.get("surfaces"), dict):
        errors.append("观测缺少 surfaces 对象")
    else:
        found = set()
        for surface, actions in observed["surfaces"].items():
            if not label(surface) or not isinstance(actions, dict):
                errors.append("观测入口格式无效")
                continue
            for key, fields in actions.items():
                pair = (surface, key)
                found.add(pair)
                if pair not in expected:
                    errors.append("发现清单范围之外或未授权的动作，请核对观测入口")
                    continue
                for name in ("input", "output"):
                    if not isinstance(fields, dict) or fields.get(name) != expected[pair].get(name):
                        errors.append(f"{surface} / {key} 的 {name} 与声明不符")
        for surface, key in sorted(set(expected) - found):
            errors.append(f"缺少实际入口 {surface} / {key}")
        status = observed.get("tests")
        for name in sorted(tests):
            if not isinstance(status, dict) or status.get(name) != "passed":
                errors.append(f"未通过或缺少测试 {name}")
    if manual is None:
        if (strict and chapters) or setup:
            errors.append("请提供对应的说明 --manual")
    else:
        guide = Guide()
        guide.feed(manual)
        guide.close()
        errors.extend(guide.errors)
        for chapter in sorted(chapters - guide.ids):
            errors.append(f"缺少说明章节 {chapter}")
        if guide.anchors - guide.ids:
            errors.append("说明存在失效的页内链接")
        if guide.actions - navigation:
            errors.append("说明跳转到未声明的界面动作")
        for chapter, target in sorted(required_links - guide.links):
            errors.append(f"说明章节 {chapter} 缺少直达入口 {target}")
        if setup:
            if not guide.chapters or guide.chapters[0] != setup:
                errors.append(f"配置教程 {setup} 应为首个 section 章节")
            if not any(chapter == setup for chapter, _ in required_links):
                errors.append("配置教程需要声明指向设置的 guide_link")
        if guide_dir is not None:
            for path, line in guide.resources:
                try:
                    if not (guide_dir / path).is_file():
                        errors.append(f"说明第 {line} 行缺少本地资源")
                except (ValueError, OSError):
                    errors.append(f"说明第 {line} 行资源路径无效")
    return errors


def unique_object(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("JSON 不能有重复字段")
    return result


def read_json(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique_object)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--observed", type=Path)
    parser.add_argument("--manual", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        manifest = read_json(args.manifest)
        observed = read_json(args.observed) if args.observed else None
        if args.observed and observed is None:
            raise ValueError("null observations")
        manual = args.manual.read_text("utf-8-sig") if args.manual else None
        errors = audit(manifest, observed, manual, args.strict,
                       args.manual.parent if args.manual else None)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(f"请检查文件路径、UTF-8 编码和 JSON 字段是否有效且唯一 ({type(exc).__name__})")
    if errors:
        for reason in errors:
            print(reason, file=sys.stderr)
        return 1
    print("所提供的清单与观测检查通过。此检查不执行应用。" if args.observed
          else "所提供的静态材料检查通过。未验证实际运行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
