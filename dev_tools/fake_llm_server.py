"""
RockTranslate — Local OpenAI-compatible server for the release self-test
Path: dev_tools/fake_llm_server.py

Answers POST /v1/chat/completions like a translation model would: the user
message holds a JSON list of segments, the answer gives each id back with a
"translated" text. No key, no network: the CI uses it to drive a real
translation request through the compiled app.

    python dev_tools/fake_llm_server.py 8765
"""

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("fake-llm: " + fmt % args + "\n")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        messages = body.get("messages") or []
        user = next((m.get("content") for m in reversed(messages) if m.get("role") == "user"), "") or ""
        ids = re.findall(r'"id"\s*:\s*"([^"]+)"', user if isinstance(user, str) else json.dumps(user))
        content = json.dumps([{"id": i, "translated": f"Traduction de test {i}"} for i in ids], ensure_ascii=False)
        answer = {
            "id": "chatcmpl-selftest", "object": "chat.completion", "created": int(time.time()),
            "model": body.get("model", "selftest"),
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }
        data = json.dumps(answer).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
