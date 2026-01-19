import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

from erp_agent_core import load_config
from erp_agent_core.embedding.openai_compatible import OpenAICompatibleEmbeddingClient
from erp_agent_core.llm.base import ChatMessage
from erp_agent_core.llm.openai_compatible import OpenAICompatibleChatClient


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _read_json(self):
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n).decode("utf-8") if n else "{}"
        return json.loads(raw)

    def _write_json(self, obj, status=200):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # noqa: N802
        _ = self._read_json()
        if self.path == "/v1/embeddings":
            self._write_json(
                {
                    "object": "list",
                    "data": [
                        {"object": "embedding", "index": 0, "embedding": [1.0, 0.0, 0.0]},
                        {"object": "embedding", "index": 1, "embedding": [0.0, 1.0, 0.0]},
                    ],
                    "model": "mock-embedding",
                }
            )
            return
        if self.path == "/v1/chat/completions":
            self._write_json(
                {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "ok"},
                            "finish_reason": "stop",
                        }
                    ],
                    "model": "mock-chat",
                }
            )
            return
        self._write_json({"error": {"message": "not found"}}, status=404)

    def log_message(self, format, *args):  # noqa: A002
        return


class TestAPIViaConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg_path = Path("tests/config/api_mock.yml")
        cls.cfg = load_config(cfg_path)

        llm_u = urlparse(str(cls.cfg.llm.base_url))
        host = llm_u.hostname or "127.0.0.1"
        port = llm_u.port or 80

        cls._httpd = HTTPServer((host, port), _Handler)
        cls._t = threading.Thread(target=cls._httpd.serve_forever, daemon=True)
        cls._t.start()

    @classmethod
    def tearDownClass(cls):
        cls._httpd.shutdown()
        cls._t.join(timeout=5)

    def test_embeddings_via_config(self):
        cli = OpenAICompatibleEmbeddingClient(self.cfg.embedding)
        vecs = cli.embed(["a", "b"])
        self.assertEqual(vecs, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])

    def test_chat_via_config(self):
        cli = OpenAICompatibleChatClient(self.cfg.llm)
        resp = cli.chat([ChatMessage(role="user", content="hi")])
        self.assertEqual(resp["choices"][0]["message"]["content"], "ok")


if __name__ == "__main__":
    unittest.main()

