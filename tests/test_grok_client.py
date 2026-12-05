"""Client tests against a local stub server -- no network, no API key needed."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from grok_log_triage.grok import GrokClient, GrokError, parse_json_payload  # noqa: E402

CANNED = {
    "model": "grok-4.7",
    "choices": [{"message": {"content": '{"diagnoses": [{"id": "i1", "confidence": "high"}]}'}}],
    "usage": {"prompt_tokens": 1200, "completion_tokens": 180},
}


class _Handler(BaseHTTPRequestHandler):
    captured: dict = {}

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        _Handler.captured = {
            "path": self.path,
            "auth": self.headers.get("Authorization"),
            "content_type": self.headers.get("Content-Type"),
            "body": json.loads(body),
        }
        payload = json.dumps(CANNED).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args) -> None:  # silence the test output
        return


class ClientAgainstStub(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_request_shape_and_usage(self) -> None:
        client = GrokClient(
            api_key="test-key", model="grok-4.7", base_url=f"http://127.0.0.1:{self.port}"
        )
        completion = client.complete("system text", "user text")

        captured = _Handler.captured
        self.assertEqual(captured["path"], "/v1/chat/completions")
        self.assertEqual(captured["auth"], "Bearer test-key")
        self.assertEqual(captured["content_type"], "application/json")
        self.assertEqual(captured["body"]["model"], "grok-4.7")
        self.assertEqual(captured["body"]["response_format"], {"type": "json_object"})
        self.assertEqual(captured["body"]["messages"][0]["role"], "system")

        self.assertEqual(completion.model, "grok-4.7")
        self.assertEqual(completion.usage.prompt_tokens, 1200)
        self.assertEqual(completion.usage.total_tokens, 1380)
        self.assertGreaterEqual(completion.latency_s, 0)

    def test_parses_the_diagnosis_payload(self) -> None:
        client = GrokClient(
            api_key="test-key", base_url=f"http://127.0.0.1:{self.port}"
        )
        payload = parse_json_payload(client.complete("s", "u").text)
        self.assertEqual(payload["diagnoses"][0]["id"], "i1")

    def test_missing_key_raises_early(self) -> None:
        with self.assertRaises(GrokError):
            GrokClient(api_key=None)


class JsonExtraction(unittest.TestCase):
    def test_fenced_block(self) -> None:
        self.assertEqual(parse_json_payload('```json\n{"a": 1}\n```'), {"a": 1})

    def test_prose_wrapped(self) -> None:
        self.assertEqual(parse_json_payload('Here you go:\n{"a": 2}\nDone.'), {"a": 2})

    def test_garbage_raises(self) -> None:
        with self.assertRaises(GrokError):
            parse_json_payload("no json at all")


if __name__ == "__main__":
    unittest.main()
