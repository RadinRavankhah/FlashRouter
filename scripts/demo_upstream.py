"""Mock multi-provider upstream used for demo data and README screenshots.

Serves OpenAI-style ``/models`` (with per-token prices) and
``/chat/completions`` for four fake providers: ``openrouter``, ``deepseek``,
``groq`` and ``zai``. The Groq mock rate-limits every other call so combo
fallback shows up in the request log.

Usage:
    python scripts/demo_upstream.py --port 20197
"""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# slug -> [(model, input $/1M, output $/1M, cache read $/1M, cache write $/1M)]
MODELS = {
    "openrouter": [
        ("anthropic/claude-sonnet-4.6", 3.0, 15.0, 0.30, 3.75),
        ("deepseek/deepseek-v4.1-flash", 0.28, 1.10, 0.028, None),
        ("qwen/qwen3.5-coder", 0.30, 1.20, 0.03, None),
    ],
    "deepseek": [
        ("deepseek-v4.1-flash", 0.28, 1.10, 0.028, None),
        ("deepseek-v4.1-pro", 0.55, 2.19, 0.055, None),
    ],
    "groq": [
        ("llama-4.1-70b", 0.59, 0.79, None, None),
        ("qwen3.5-32b", 0.29, 0.59, None, None),
    ],
    "zai": [
        ("glm-5-air", 0.20, 1.00, 0.02, None),
        ("glm-5", 0.60, 2.20, 0.06, None),
    ],
}

COUNTER = {"n": 0}
GROQ_CALLS = {"n": 0}
LOCK = threading.Lock()


def model_list(slug: str) -> dict:
    data = []
    for model, price_in, price_out, cache_read, cache_write in MODELS[slug]:
        pricing = {
            "prompt": str(price_in / 1_000_000),
            "completion": str(price_out / 1_000_000),
        }
        if cache_read:
            pricing["input_cache_read"] = str(cache_read / 1_000_000)
        if cache_write:
            pricing["input_cache_write"] = str(cache_write / 1_000_000)
        data.append({"id": model, "pricing": pricing})
    return {"data": data}


def usage_for(prompt: int, model: str, n: int) -> dict:
    cacheable = "claude" in model or "deepseek" in model or "glm" in model
    cached = int(prompt * (0.35 + 0.04 * (n % 5))) if cacheable else 0
    completion = 140 + (n % 7) * 70
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "prompt_tokens_details": {"cached_tokens": cached},
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send_json(self, status: int, payload: dict, extra: dict | None = None) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parts = [part for part in self.path.split("?")[0].split("/") if part]
        if len(parts) >= 2 and parts[0] in MODELS and parts[1:] == ["v1", "models"]:
            self._send_json(200, model_list(parts[0]))
        else:
            self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        parts = [part for part in self.path.split("?")[0].split("/") if part]
        chat = ["v1", "chat", "completions"]
        if not (len(parts) >= 2 and parts[0] in MODELS and parts[1:] == chat):
            self._send_json(404, {"error": {"message": "not found"}})
            return
        slug = parts[0]
        length = int(self.headers.get("Content-Length", "0") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            payload = {}
        model = str(payload.get("model", "unknown"))
        stream = bool(payload.get("stream"))
        messages = payload.get("messages") or []
        prompt_chars = sum(len(str(message.get("content", ""))) for message in messages)
        prompt = max(1500, min(52000, prompt_chars))

        if slug == "groq":
            with LOCK:
                GROQ_CALLS["n"] += 1
                groq_n = GROQ_CALLS["n"]
            if groq_n % 2 == 1:
                body = json.dumps(
                    {
                        "error": {
                            "message": "Rate limit exceeded: take a short break",
                            "type": "rate_limit_error",
                        }
                    }
                ).encode()
                self.send_response(429)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Retry-After", "15")
                self.end_headers()
                self.wfile.write(body)
                return

        with LOCK:
            COUNTER["n"] += 1
            n = COUNTER["n"]
        usage = usage_for(prompt, model, n)
        completion_id = f"chatcmpl-demo-{n:04d}"

        if not stream:
            self._send_json(
                200,
                {
                    "id": completion_id,
                    "object": "chat.completion",
                    "created": 1735000000 + n,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": f"Done — updated via {model}.",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": usage,
                },
            )
            return

        chunks = []

        def emit(obj: dict) -> None:
            chunks.append(f"data: {json.dumps(obj)}\n\n".encode())

        base = {"id": completion_id, "object": "chat.completion.chunk",
                "created": 1735000000 + n, "model": model}
        emit({**base, "choices": [
            {"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}
        ]})
        for piece in ["Done — ", "updated ", f"via {model}."]:
            emit({**base, "choices": [
                {"index": 0, "delta": {"content": piece}, "finish_reason": None}
            ]})
        emit({**base, "choices": [
            {"index": 0, "delta": {}, "finish_reason": "stop"}
        ], "usage": usage})
        chunks.append(b"data: [DONE]\n\n")
        body = b"".join(chunks)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock upstream for FlashRouter demos")
    parser.add_argument("--port", type=int, default=20197)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"[demo-upstream] listening on http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
