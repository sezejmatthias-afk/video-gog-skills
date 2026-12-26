"""Regression checks for the skill. Uses only disposable files and the loopback interface."""
import http.client
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True
from check_app import audit, read_json
from inspect_project import inspect
from mock_provider import Fixture, MODEL

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"


class SkillFiles(unittest.TestCase):
    def test_on_demand_guides(self):
        entry = (ROOT / "SKILL.md").read_text("utf-8")
        self.assertTrue(entry.startswith("---\nname: smart-app-builder\n"))
        links = re.findall(r"\]\((references/[^)]+\.md)\)", entry)
        self.assertCountEqual(links, [p.relative_to(ROOT).as_posix()
                                      for p in (ROOT / "references").glob("*.md")])
        self.assertIn("references/new-app.md", links)
        self.assertIn("references/retrofit.md", links)
        self.assertIn("$smart-app-builder", (ROOT / "agents/openai.yaml").read_text("utf-8"))
        guides = [ROOT / path for path in links]
        content = ""
        for guide in guides:
            text = guide.read_text("utf-8")
            content += text
            for link in re.findall(r"\]\(([^)]+)\)", text):
                if "://" in link or link.startswith("#"):
                    continue
                target = (guide.parent / link.split("#")[0]).resolve()
                self.assertTrue(ROOT in target.parents and target.is_file(), guide.name)
        for p in [*ASSETS.glob("*"), *(ROOT / "scripts").glob("*.py")]:
            self.assertIn(p.name, content, p.name)

    def test_template_starts_offline(self):
        config = read_json(ASSETS / "providers.json")
        selected = [p for p in config["providers"] if p["enabled"]]
        self.assertEqual(len(selected), 1)
        self.assertEqual(config["defaults"]["text"], selected[0]["id"])
        self.assertEqual(selected[0]["protocol"], "mock")
        self.assertEqual(selected[0]["model"], MODEL)
        for p in config["providers"]:
            self.assertFalse({"key", "api_key", "token"} & set(p))
            self.assertTrue(not p["base_url"] or ".invalid/" in p["base_url"])

    def test_inspection_is_bounded_and_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            files = ["app.py", "package.json", "README.md", "docs/manual.html", "src/api.py",
                     "src/providers.py", "src/schema.sql", "tests/test_app.py", ".env",
                     "node_modules/lib/main.py", "src/secret-api.py", "data/store.py"]
            for name in files:
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"raise Exception('do not run')")
            got = inspect(root)
            self.assertEqual(got["hints"]["entry"], ["app.py"])
            self.assertEqual(got["hints"]["interfaces"], ["src/api.py"])
            self.assertEqual(got["hints"]["storage"], ["src/schema.sql"])
            self.assertTrue(all(got["hints"].values()))
            self.assertTrue(inspect(root, depth=0)["truncated"])
            self.assertEqual(inspect(root, limit=2)["examined"], 2)
            self.assertTrue(inspect(root, limit=2)["truncated"])
            self.assertEqual(sum(p.is_file() for p in root.rglob("*")), len(files))
            self.assertTrue(all((root / f).read_bytes().startswith(b"raise") for f in files))


class Capabilities(unittest.TestCase):
    def setUp(self):
        self.example = read_json(ASSETS / "capabilities.json")
        self.guide = (ASSETS / "manual.html").read_text("utf-8")
        self.scope = {"schema": 1, "actions": [self.example["actions"][0]]}
        fields = {"input": {"query": "string"}, "output": {"items": "array"}}
        self.record = {"surfaces": {"gui": {"asset.search": fields},
                                    "mcp": {"asset.search": fields}},
                       "tests": {"search.same-results": "passed", "search.from-home": "passed",
                                 "search.from-guide": "passed"}}
        self.single = '<section id="search"><button data-open="asset.search">搜索</button></section>'

    def check(self):
        return audit(self.scope, self.record, self.single, True)

    def test_valid_static_and_observed(self):
        self.assertEqual(audit(self.example, manual=self.guide, guide_dir=ASSETS), [])
        self.assertEqual(self.check(), [])

    def test_strict_requires_evidence(self):
        self.assertTrue(audit(self.scope, strict=True, manual=self.single))
        self.assertTrue(audit(self.scope, self.record, strict=True))
        self.record["tests"]["search.same-results"] = "skipped"
        self.assertTrue(self.check())

    def test_independent_gui_paths(self):
        for path in ("search.from-home", "search.from-guide"):
            with self.subTest(path=path):
                self.record["tests"][path] = "skipped"
                self.assertTrue(self.check())
                self.record["tests"][path] = "passed"
        self.assertEqual(self.check(), [])

    def test_legacy_manifest_without_jump(self):
        action = self.scope["actions"][0]
        action.pop("guide_link")
        action["tests"] = ["search.same-results"]
        self.assertEqual(self.check(), [])
        self.single = '<p id="search">在资料库中搜索</p>'
        self.assertEqual(self.check(), [])

    def test_guide_links_require_the_registered_chapter_and_target(self):
        alias = self.single.replace("data-open", "data-guide-action")
        self.assertEqual(audit(self.scope, self.record, alias, True), [])
        for manual in (
            self.single.replace('data-open=', 'data-unused='),
            self.single.replace('data-open=', 'data-guide-action="asset.search" data-open='),
            alias.replace("asset.search", ""),
            alias.replace("asset.search", "unknown"),
            '<section id="search"></section><section id="another">'
            '<button data-open="asset.search">搜索</button></section>',
        ):
            with self.subTest(fragment=manual):
                self.assertTrue(audit(self.scope, self.record, manual, True))
        wrong = self.guide.replace("draft.review", "draft.adopt")
        self.assertTrue(audit(self.example, manual=wrong))

    def model_manual(self):
        setup = (ASSETS / "model-setup.html").read_text("utf-8")
        self.example["setup_chapter"] = "model-setup"
        for target in ("settings.text", "defaults.text"):
            self.example["actions"].append({
                "id": "open." + target, "title": target, "scope": "app",
                "input": {}, "output": {}, "effects": ["read"], "approval": "scope",
                "surfaces": ["gui"], "tests": ["open." + target],
                "manual": "model-setup", "guide_link": target,
            })
        return setup

    def test_optional_setup_chapter(self):
        self.assertEqual(audit(self.example, manual=self.guide), [])
        setup = self.model_manual()
        manual = self.guide.replace("<!-- model-setup -->", setup)
        self.assertEqual(audit(self.example, manual=manual, guide_dir=ASSETS), [])
        self.assertTrue(audit(self.example))
        self.assertTrue(audit(self.example, manual=self.guide))
        self.assertTrue(audit(self.example, manual=self.guide.replace("</main>", setup + "</main>")))
        self.assertTrue(audit(self.example, manual=manual.replace('data-open="settings.text"', "")))
        self.assertTrue(audit(self.example, manual=manual.replace('id="model-setup"', 'id="missing"')))

    def test_invalid_setup_declarations(self):
        for invalid in ([], False, "", None, {}):
            with self.subTest(value=invalid):
                self.scope["setup_chapter"] = invalid
                self.assertTrue(self.check())
        self.scope["setup_chapter"] = "search"
        self.scope["actions"][0].pop("guide_link")
        self.assertTrue(self.check())

    def test_missing_surface_and_extra_action(self):
        mcp = self.record["surfaces"].pop("mcp")
        self.assertTrue(self.check())
        self.record["surfaces"]["mcp"] = {**mcp, "draft.adopt": {}}
        self.assertTrue(self.check())

    def test_field_drift(self):
        self.record["surfaces"]["mcp"]["asset.search"] = {"input": {}, "output": {}}
        self.assertTrue(self.check())

    def test_invalid_and_conflicting_manifests(self):
        self.assertTrue(audit({}))
        self.scope["actions"][0]["excluded"] = {"gui": "只读"}
        self.assertTrue(self.check())
        self.scope["actions"][0].pop("excluded")
        self.scope["actions"] *= 2
        self.assertTrue(self.check())
        self.assertTrue(audit({"schema": 1, "actions": [None, {"id": "x", "tests": [[]]}]}))

    def test_tool_only_does_not_require_gui(self):
        self.scope["actions"][0]["surfaces"] = ["mcp"]
        self.scope["actions"][0].pop("manual")
        self.record["surfaces"].pop("gui")
        self.assertTrue(audit(self.scope, self.record, strict=True))
        self.scope["actions"][0].pop("guide_link")
        self.assertEqual(audit(self.scope, self.record, strict=True), [])

    def test_private_gesture_cannot_be_shared_or_dispatched_by_help(self):
        private = {"id": "credential.copy", "title": "复制密钥", "scope": "service",
                   "input": {"provider": "string"}, "output": {"copied": "bool"},
                   "effects": ["credential_reveal"], "approval": "user_gesture",
                   "surfaces": ["gui"], "tests": ["copy.fixture"], "manual": "model",
                   "guide_link": "settings.current"}
        manifest = {"schema": 1, "actions": [private]}
        guide = '<section id="model"><button data-open="settings.current">设置</button></section>'
        observed = {"surfaces": {"gui": {private["id"]: {
            k: private[k] for k in ("input", "output")}}}, "tests": {"copy.fixture": "passed"}}
        self.assertEqual(audit(manifest, observed, guide, True), [])
        for change in ({"surfaces": ["gui", "mcp"]}, {"surfaces": ["http"]},
                       {"approval": "scope"}, {"guide_link": "credential.copy"}):
            with self.subTest(change=change):
                sample = {"schema": 1, "actions": [{**private, **change}]}
                self.assertTrue(audit(sample))
        self.assertTrue(audit(manifest, manual=guide.replace("settings.current", "credential.copy")))
        observed["surfaces"]["agent"] = observed["surfaces"]["gui"]
        self.assertTrue(audit(manifest, observed, guide, True))
        del private["guide_link"]
        self.assertTrue(audit(manifest))

    def test_bad_guide(self):
        bad = ['<a href="#missing">', '<img src="https://invalid.example/a" alt="">',
               '<div id="search">', '<button data-open="unknown">', '<img src="missing.png" alt="图">']
        for fragment in bad:
            with self.subTest(fragment=fragment):
                self.assertTrue(audit(self.scope, self.record, self.single + fragment, True, ASSETS))
        self.single = '<section id="elsewhere"></section>'
        self.assertTrue(self.check())


class ToolLoop(unittest.TestCase):
    """Exercise both wire formats and a small independent read-only fixture client."""

    def setUp(self):
        self.server = Fixture("tool-loop")
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.shutdown)

    def start(self, responses):
        self.responses = responses
        self.route = "/v1/responses" if responses else "/v1/chat/completions"
        self.items = [{"role": "user", "content": "private-fixture-input"}]
        tools = []
        for name in ("fixture_read", "fixture_verify"):
            fields = ["id"] if name == "fixture_read" else ["id", "version"]
            fn = {"name": name, "parameters": {"type": "object", "required": fields,
                  "properties": {k: {"type": "string"} for k in fields}}}
            tools.append({"type": "function", **fn} if responses else {"type": "function", "function": fn})
        self.body = {"model": MODEL, "tools": tools}
        if responses:
            self.body.update(input=self.items, reasoning={"effort": "high"})
        else:
            self.body.update(messages=self.items, reasoning_effort="high")

    def send(self, expected=200):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            client.request("POST", self.route, json.dumps(self.body), {"Content-Type": "application/json"})
            response = client.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected)
            self.assertNotIn(b"private-fixture-input", data)
            return json.loads(data)
        finally:
            client.close()

    def invoke(self, count):
        reply = self.send()
        calls = []
        if self.responses:
            for item in reply["output"]:
                self.assertEqual(item["type"], "function_call")
                self.assertNotEqual(item["id"], item["call_id"])
                calls.append((item["call_id"], item))
                self.items.append(item)
        else:
            choice = reply["choices"][0]
            self.assertEqual(choice["finish_reason"], "tool_calls")
            self.items.append(choice["message"])
            for call in choice["message"]["tool_calls"]:
                calls.append((call["id"], call["function"]))
        self.assertEqual(len(calls), count)
        self.assertEqual(len(set(cid for cid, _ in calls)), count)
        self.assertEqual({fn["name"] for _, fn in calls}, {"fixture_read" if count == 2 else "fixture_verify"})
        versions = {"a": "v1", "b": "v2"}
        results = []
        for cid, fn in reversed(calls):  # Independent reads may finish out of order.
            args = json.loads(fn["arguments"])
            data = {"id": args["id"], "version": versions[args["id"]]}
            if fn["name"] == "fixture_verify":
                self.assertEqual(args, {"id": "b", "version": "v2"})
                data["status"] = "ok" if args == data else "stale"
            value = json.dumps(data)
            results.append({"type": "function_call_output", "call_id": cid, "output": value}
                           if self.responses else {"role": "tool", "tool_call_id": cid, "content": value})
        self.items.extend(results)

    def exercise(self, responses):
        self.start(responses)
        self.invoke(2)
        self.invoke(1)
        final = self.send()
        if responses:
            self.assertEqual(final["output"][0]["type"], "message")
            self.assertTrue(final["output"][0]["content"][0]["text"])
        else:
            self.assertEqual(final["choices"][0]["finish_reason"], "stop")
            self.assertNotIn("tool_calls", final["choices"][0]["message"])
        self.assertEqual((self.server.submissions, self.server.requests), (3, 3))

    def test_parallel_chat_and_verify(self):
        self.exercise(False)

    def test_parallel_responses_and_verify(self):
        self.exercise(True)

    def test_mismatched_history_is_rejected(self):
        for mode in (False, True):
            with self.subTest(responses=mode):
                self.start(mode)
                self.invoke(2)
                last = self.items.pop()
                self.send(400)  # incomplete group
                self.items.append(self.items[-1].copy())
                self.send(400)  # duplicate receipt
                self.items[-1] = last
                key = "call_id" if mode else "tool_call_id"
                old_id = last[key]
                last[key] = "fc_" + old_id
                self.send(400)
                last[key] = old_id
                last["output" if mode else "content"] = json.dumps({"id": "a", "version": "stale"})
                self.send(400)
        self.assertEqual(self.server.submissions, 2)

    def test_unoffered_tools_and_mixed_protocol(self):
        for mode in (False, True):
            with self.subTest(responses=mode):
                self.start(mode)
                self.body["tools"] = []
                self.send(400)
                self.start(mode)
                self.body["reasoning_effort" if mode else "reasoning"] = "high"
                self.send(400)
                self.start(mode)
                self.body["stream"] = True
                self.send(400)
        self.assertEqual(self.server.submissions, 0)


class MockAPI(unittest.TestCase):
    def request(self, scenario="ok", method="POST", timeout=3, **overrides):
        with Fixture(scenario) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            server.timeout = 3
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            client = http.client.HTTPConnection(*server.server_address, timeout=timeout)
            try:
                body = {"model": MODEL, "messages": [{"role": "user", "content": "private-input"}]}
                body.update(overrides)
                if method == "GET":
                    client.request("GET", "/v1/models")
                else:
                    client.request("POST", "/v1/chat/completions", json.dumps(body),
                                   {"Content-Type": "application/json"})
                response = client.getresponse()
                data = response.read()
                self.assertNotIn(b"private-input", data)
                return response.status, data, server.submissions
            finally:
                client.close()
                thread.join(4)
                self.assertFalse(thread.is_alive())

    def test_catalog_and_generation(self):
        code, data, submitted = self.request(method="GET")
        self.assertEqual((code, json.loads(data)["data"][0]["id"], submitted), (200, MODEL, 0))
        code, data, submitted = self.request()
        self.assertEqual((code, submitted), (200, 1))
        self.assertTrue(json.loads(data)["choices"][0]["message"]["content"])

    def test_failures(self):
        self.assertEqual(self.request("auth")[0], 401)
        self.assertEqual(self.request("rate-limit")[0], 429)
        with self.assertRaises(json.JSONDecodeError):
            json.loads(self.request("malformed")[1])

    def test_invalid_requests(self):
        for overrides in ({"messages": []}, {"messages": [None]}, {"model": "other"}, {"stream": True}):
            code, _, submitted = self.request(**overrides)
            self.assertEqual((code, submitted), (400, 0))

    def test_timeout(self):
        with self.assertRaises(TimeoutError):
            self.request("timeout", timeout=.2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
