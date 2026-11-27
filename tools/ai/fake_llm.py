"""A tiny OpenAI-compatible chat server for testing the CoreBase AI assistant without a GPU.

It behaves like a model that always uses tools: on a fresh question it calls one tool chosen by
keywords; once a tool result is in the conversation it answers with a short summary of that JSON.
Set FAKE_LLM_TEXT_CALLS=1 to emit Qwen-style <tool_call> text instead of native tool_calls.

    python3 tools/ai/fake_llm.py 8099        # then point CoreBase at http://127.0.0.1:8099
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("FAKE_LLM_KEY", "")
REQUESTS: list = []


def plan(question: str) -> tuple[str, dict]:
    q = question.lower()
    if "metres" in q or "meters" in q:
        rock = next((w.upper() for w in ("bas", "grn", "cht", "bif", "sst") if w in q), "BAS")
        return "query_data", {"project": "Regression", "table": "Lithostructural Log", "filter": f"{{Lithology}} = '{rock}'",
                              "columns": ["Hole Number", "Thickness"], "limit": 5}
    if "gold" in q or " au" in q:
        return "assay_results", {"project": "Regression", "analyte": "Au", "limit": 3}
    if "qaqc" in q or "standard" in q:
        return "qaqc_summary", {"project": "Regression"}
    m = re.search(r"\b([a-z]{1,6}-\d{2,5})\b", q)
    if "hole" in q and m:
        return "get_hole", {"hole": m.group(1).upper()}
    return "list_projects", {}


def answer(tool_json: str) -> str:
    d = json.loads(tool_json.split('..."(truncated')[0] + ("" if '..."(truncated' not in tool_json else "}"))
    if "error" in d:
        return "Tool error: " + d["error"]
    if "sum_thickness_m" in d:
        return f"Total {d['sum_thickness_m']} m in {d['total_rows']} intervals, e.g. {d['rows'][0][0]}."
    if "results" in d and d["results"]:
        r = d["results"][0]
        return f"Highest {r['analyte']} is {r['value']} {r['unit']} in {r['hole']} at {r['from']}-{r['to']} m."
    if "dispatches" in d:
        return f"{len(d['dispatches'])} dispatches; {d['samples_not_yet_dispatched']} samples not yet dispatched."
    if "hole" in d:
        return f"{d['hole']} is {d['status']} / {d['state']}."
    if "projects" in d:
        return "Projects: " + ", ".join(p["project"] for p in d["projects"])
    return "Done."


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _auth(self) -> bool:
        if KEY and self.headers.get("Authorization") != f"Bearer {KEY}":
            self._send(401, {"error": "unauthorized"})
            return False
        return True

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/health"):
            return self._send(200, {"status": "ok"})
        if not self._auth():
            return
        if self.path.startswith("/v1/models"):
            return self._send(200, {"object": "list", "data": [{"id": "fake-qwen"}]})
        self._send(404, {})

    def do_POST(self):
        if not self._auth():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        REQUESTS.append(body)
        msgs = body["messages"]
        tool_msgs = [m for m in msgs if m["role"] == "tool"]
        last_user = next(m["content"] for m in reversed(msgs) if m["role"] == "user")
        if tool_msgs and msgs[-1]["role"] == "tool":
            msg = {"role": "assistant", "content": answer(tool_msgs[-1]["content"])}
        elif "ready" in last_user and not body.get("tools"):
            msg = {"role": "assistant", "content": "ready"}
        else:
            name, args = plan(last_user)
            if os.environ.get("FAKE_LLM_XML_CALLS"):
                params = "".join(f"<parameter={k}>\n{json.dumps(v) if not isinstance(v, str) else v}\n</parameter>\n" for k, v in args.items())
                msg = {"role": "assistant", "content": f"<tool_call>\n<function={name}>\n{params}</function>\n</tool_call>"}
            elif os.environ.get("FAKE_LLM_TEXT_CALLS"):
                msg = {"role": "assistant", "content": f'<tool_call>\n{json.dumps({"name": name, "arguments": args})}\n</tool_call>'}
            else:
                msg = {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
        self._send(200, {"choices": [{"index": 0, "message": msg, "finish_reason": "stop"}]})


def serve(port: int = 0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    s = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8099)
    print(f"fake LLM on http://127.0.0.1:{s.server_address[1]}")
    threading.Event().wait()
