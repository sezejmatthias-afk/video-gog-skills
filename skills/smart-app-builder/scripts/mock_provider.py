"""An offline, time-limited text API fixture. No upstream, real credentials or request logging."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import time

SCENARIOS = ("ok", "auth", "rate-limit", "timeout", "malformed", "tool-loop")
MODEL = "demo-text"


# Fixed, inert fixture calls. Reconstruct progress only from replayed protocol
# items, never from the request count. Do not store prompts or run client tools.
STEPS = (
    {"call_a": ("fixture_read", {"id": "a"}, {"id": "a", "version": "v1"}),
     "call_b": ("fixture_read", {"id": "b"}, {"id": "b", "version": "v2"})},
    {"call_verify": ("fixture_verify", {"id": "b", "version": "v2"},
                     {"id": "b", "version": "v2", "status": "ok"})},
)


def decode_data(value):
    if not isinstance(value, str):
        raise ValueError
    return json.loads(value)


def check_turns(items, responses):
    """Require complete assistant calls and one matching result for each ID."""
    if not isinstance(items, list) or not items:
        raise ValueError
    step, requested, answered, has_user = 0, set(), set(), False
    for item in items:
        if not isinstance(item, dict):
            raise ValueError
        role, kind = item.get("role"), item.get("type")
        if role in ("system", "developer", "user") and kind in (None, "message"):
            if requested or step or not isinstance(item.get("content"), str):
                raise ValueError
            has_user |= role == "user"
            continue
        if not has_user or step >= len(STEPS):
            raise ValueError
        expected = STEPS[step]
        if (responses and kind == "function_call") or (not responses and role == "assistant"):
            calls = [item] if responses else item.get("tool_calls")
            if not isinstance(calls, list) or not calls or answered or (not responses and requested):
                raise ValueError
            for call in calls:
                if not isinstance(call, dict):
                    raise ValueError
                cid = call.get("call_id" if responses else "id")
                fn = call if responses else call.get("function")
                if not isinstance(cid, str) or cid not in expected or cid in requested:
                    raise ValueError
                name, args, _ = expected[cid]
                if (not isinstance(fn, dict) or fn.get("name") != name
                        or (not responses and call.get("type") != "function")
                        or decode_data(fn.get("arguments")) != args):
                    raise ValueError
                requested.add(cid)
            continue
        if (responses and kind == "function_call_output") or (not responses and role == "tool"):
            cid = item.get("call_id" if responses else "tool_call_id")
            if (not isinstance(cid, str) or requested != set(expected) or cid not in requested
                    or cid in answered or decode_data(item.get("output" if responses else "content")) != expected[cid][2]):
                raise ValueError
            answered.add(cid)
            if answered == requested:
                step += 1
                requested.clear()
                answered.clear()
            continue
        raise ValueError
    if not has_user or requested:
        raise ValueError
    return step


def tool_reply(body, responses):
    # This fixture uses only explicit replay. Catch mixed protocol fields
    # without pretending to validate a particular provider's reasoning tiers.
    other_fields = ("messages", "reasoning_effort") if responses else ("input", "reasoning")
    if body.get("previous_response_id") or any(key in body for key in other_fields):
        raise ValueError
    if responses and "reasoning" in body and not isinstance(body["reasoning"], dict):
        raise ValueError
    step = check_turns(body.get("input" if responses else "messages"), responses)
    expected = STEPS[step] if step < len(STEPS) else {}
    tools = body.get("tools", [])
    if not isinstance(tools, list):
        raise ValueError
    offered = set()
    for tool in tools:
        if not isinstance(tool, dict) or tool.get("type") != "function":
            raise ValueError
        fn = tool if responses else tool.get("function")
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
            raise ValueError
        offered.add(fn["name"])
    calls = []
    for cid, (name, args, _) in expected.items():
        if name not in offered:
            raise ValueError
        fn = {"name": name, "arguments": json.dumps(args)}
        if responses:
            calls.append({"type": "function_call", "id": "fc_" + cid, "call_id": cid,
                          "status": "completed", **fn})
        else:
            calls.append({"type": "function", "id": cid, "function": fn})
    final = "已核对测试对象 b 的 v2 版本。"
    if responses:
        message = {"id": "msg_fixture", "type": "message", "role": "assistant", "status": "completed",
                   "content": [{"type": "output_text", "text": final, "annotations": []}]}
        return {"id": f"resp_fixture_{step}", "model": MODEL, "created_at": 0,
                "object": "response", "status": "completed", "output": calls or [message]}
    message = {"role": "assistant", "content": None if calls else final}
    if calls:
        message["tool_calls"] = calls
    return {"id": f"chatcmpl_fixture_{step}", "object": "chat.completion", "created": 0,
            "model": MODEL, "choices": [{"index": 0, "message": message,
                                         "finish_reason": "tool_calls" if calls else "stop"}]}


class Handler(BaseHTTPRequestHandler):
    server_version = "LocalFixture/1"

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def send_body(self, status, payload):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            if status == 429:
                self.send_header("Retry-After", "1")
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionError, TimeoutError):
            pass

    def fail(self, code, reason):
        self.send_body(code, {"error": {"message": reason, "type": "mock_error"}})

    def do_GET(self):
        if self.path.split("?")[0] != "/v1/models":
            return self.fail(404, "Unknown test route")
        if self.server.scenario == "auth":
            return self.fail(401, "Mock credential rejected")
        self.send_body(200, {"object": "list", "data": [
            {"id": MODEL, "object": "model", "owned_by": "local-mock"}
        ]})

    def do_POST(self):
        route = self.path.split("?")[0]
        loop = self.server.scenario == "tool-loop"
        if route != "/v1/chat/completions" and not (loop and route == "/v1/responses"):
            return self.fail(404, "Unknown test route")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 262144:
                return self.fail(413, "Expected a small JSON test request")
            body = json.loads(self.rfile.read(length))
        except (ValueError, TimeoutError, RecursionError):
            return self.fail(400, "Invalid test request")
        if not isinstance(body, dict) or body.get("model") != MODEL:
            return self.fail(400, "Select demo-text")
        if loop:
            if body.get("stream"):
                return self.fail(400, "Select non-streaming mode")
            try:
                reply = tool_reply(body, route == "/v1/responses")
            except (ValueError, RecursionError):
                return self.fail(400, "Expected fixture tools, full history and paired results")
            self.server.submissions += 1
            return self.send_body(200, reply)
        if body.get("stream") or body.get("tools"):
            return self.fail(400, "Fixture supports non-streaming text only")
        if not isinstance(body.get("messages"), list) or not body["messages"]:
            return self.fail(400, "Expected test messages")
        for message in body["messages"]:
            if (not isinstance(message, dict) or message.get("role") not in ("system", "developer", "user", "assistant")
                    or not isinstance(message.get("content"), str)):
                return self.fail(400, "Expected role and text content")
        self.server.submissions += 1
        scenario = self.server.scenario
        if scenario == "auth":
            return self.fail(401, "Mock credential rejected")
        if scenario == "rate-limit":
            return self.fail(429, "Mock limit reached")
        if scenario == "malformed":
            return self.send_body(200, b'{"choices":')
        if scenario == "timeout":
            time.sleep(1.2)
        self.send_body(200, {
            "id": "mock-" + str(self.server.submissions), "object": "chat.completion",
            "created": 0, "model": MODEL,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "本地模拟建议，待确认。"},
                         "finish_reason": "stop"}],
        })


class Fixture(HTTPServer):
    def __init__(self, scenario="ok"):
        if scenario not in SCENARIOS:
            raise ValueError("unknown scenario")
        self.scenario = scenario
        self.submissions = 0
        self.requests = 0
        super().__init__(("127.0.0.1", 0), Handler)

    def finish_request(self, request, client_address):
        self.requests += 1
        super().finish_request(request, client_address)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default="ok")
    parser.add_argument("--max-requests", type=int, default=10)
    parser.add_argument("--lifetime", type=int, default=120, help="Time limit in seconds")
    args = parser.parse_args()
    if args.max_requests < 1 or args.lifetime < 1:
        parser.error("choose positive limits")
    with Fixture(args.scenario) as server:
        server.timeout = .2
        print(json.dumps({"base_url": f"http://127.0.0.1:{server.server_port}/v1",
                          "model": MODEL, "scenario": args.scenario}), flush=True)
        until = time.monotonic() + args.lifetime
        try:
            while server.requests < args.max_requests and time.monotonic() < until:
                server.handle_request()
        except KeyboardInterrupt:
            pass
        print(json.dumps({"requests": server.requests, "submissions": server.submissions}), flush=True)


if __name__ == "__main__":
    main()
