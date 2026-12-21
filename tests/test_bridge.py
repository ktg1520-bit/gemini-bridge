"""Tests for ask_gemini.py. They run against a local fake API, so no key or network is needed.

Run:  python3 -m unittest discover -s tests -v
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ask_gemini.py")
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


class FakeGemini(BaseHTTPRequestHandler):
    requests = []   # bodies of POST requests, newest last
    script = []     # status codes to answer with before answering 200

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, {"models": [
            {"name": "models/gemini-test", "displayName": "Test", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/embed-test", "displayName": "Embed", "supportedGenerationMethods": ["embedContent"]},
        ]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeGemini.requests.append({"path": self.path, "body": body, "key": self.headers.get("x-goog-api-key")})
        if FakeGemini.script:
            code = FakeGemini.script.pop(0)
            return self._send(code, {"error": {"message": "busy"}})
        n = len(body["contents"])
        self._send(200, {
            "candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": f"answer {n}"}]},
                            "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 500, "thoughtsTokenCount": 500},
        })


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeGemini)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        FakeGemini.requests.clear()
        FakeGemini.script.clear()

    def tearDown(self):
        self.home.cleanup()

    def run_cli(self, *args, stdin=None, **env):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("GEMINI_", "GOOGLE_API", "LC_", "LANG"))}
        e.update({"GEMINI_API_KEY": "test-key", "GEMINI_BRIDGE_HOME": self.home.name,
                  "GEMINI_BRIDGE_API_BASE": f"http://127.0.0.1:{self.server.server_port}",
                  "GEMINI_BRIDGE_RETRY_BASE": "0", "GEMINI_BRIDGE_LANG": "en", "NO_PROXY": "127.0.0.1"})
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            e.pop(k, None)
        e.update(env)
        return subprocess.run([sys.executable, SCRIPT, *args], input=stdin, capture_output=True,
                              text=True, env=e, encoding="utf-8")

    def path(self, name):
        return os.path.join(self.home.name, name)

    def test_one_shot_hides_thoughts_and_records_usage(self):
        r = self.run_cli("hello", "-m", "gemini-2.5-flash")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "answer 1")
        self.assertEqual(FakeGemini.requests[0]["key"], "test-key")
        with open(self.path("usage.json")) as f:
            month = list(json.load(f)["months"].values())[0]
        self.assertEqual((month["req"], month["in"], month["out"]), (1, 1000, 1000))
        self.assertAlmostEqual(month["usd"], (1000 * 0.30 + 1000 * 2.50) / 1e6)

    def test_stdin(self):
        r = self.run_cli("-", stdin="from a pipe")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(FakeGemini.requests[0]["body"]["contents"][0]["parts"][0]["text"], "from a pipe")

    def test_utf8_pipe_and_session_history(self):
        text = "안녕하세요 · Gemini"
        env = {"PYTHONIOENCODING": ""}
        if os.name == "nt":
            env["PYTHONUTF8"] = "0"
        r = self.run_cli("-s", "utf8", "-", stdin=text, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(FakeGemini.requests[0]["body"]["contents"][0]["parts"][0]["text"], text)
        shown = self.run_cli("--show", "utf8", **env)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn(text, shown.stdout)

    def test_session_continues_and_keeps_role(self):
        self.run_cli("-s", "talk", "--role", "reviewer", "first")
        r = self.run_cli("-s", "talk", "second")
        self.assertEqual(r.stdout.strip(), "answer 3")
        body = FakeGemini.requests[1]["body"]
        self.assertEqual([c["role"] for c in body["contents"]], ["user", "model", "user"])
        self.assertIn("reviewer", body["systemInstruction"]["parts"][0]["text"])
        listed = self.run_cli("--sessions").stdout
        self.assertTrue(listed.startswith("talk\t2\t"), listed)
        self.assertIn("answer 3", self.run_cli("--show", "talk").stdout)
        self.run_cli("-s", "talk", "--new", "again")
        self.assertEqual(len(FakeGemini.requests[2]["body"]["contents"]), 1)

    def test_text_and_image_attachments(self):
        with open(self.path("note.md"), "w") as f:
            f.write("some notes")
        with open(self.path("shot.png"), "wb") as f:
            f.write(PNG)
        r = self.run_cli("-s", "img", "-f", self.path("note.md"), "-f", self.path("shot.png"), "look")
        self.assertEqual(r.returncode, 0, r.stderr)
        parts = FakeGemini.requests[0]["body"]["contents"][0]["parts"]
        self.assertEqual(parts[0]["inlineData"]["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(parts[0]["inlineData"]["data"]), PNG)
        self.assertIn('<file name="note.md">', parts[1]["text"])
        with open(self.path("sessions/img.json")) as f:
            saved = f.read()
        self.assertNotIn("inlineData", saved)   # images are not stored in the history
        self.assertIn("shot.png", saved)

    def test_custom_role_file_and_system_file(self):
        os.makedirs(self.path("roles"))
        with open(self.path("roles/pirate.md"), "w") as f:
            f.write("Talk like a pirate.")
        self.assertIn("pirate", self.run_cli("--list-roles").stdout)
        self.run_cli("--role", "pirate", "hi")
        self.assertEqual(FakeGemini.requests[0]["body"]["systemInstruction"]["parts"][0]["text"],
                         "Talk like a pirate.")
        self.assertEqual(self.run_cli("--role", "nobody", "hi").returncode, 2)

    def test_retries_then_succeeds(self):
        FakeGemini.script.extend([503, 429])
        r = self.run_cli("hello")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(FakeGemini.requests), 3)

    def test_gives_up_with_exit_codes(self):
        FakeGemini.script.extend([429, 429, 429])
        self.assertEqual(self.run_cli("hello").returncode, 3)
        FakeGemini.script.extend([400])
        self.assertEqual(self.run_cli("hello").returncode, 4)

    def test_daily_cap(self):
        self.assertEqual(self.run_cli("one", GEMINI_BRIDGE_DAILY_REQ="1").returncode, 0)
        r = self.run_cli("two", GEMINI_BRIDGE_DAILY_REQ="1")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(len(FakeGemini.requests), 1)

    def test_monthly_cap(self):
        self.run_cli("one", "-m", "gemini-2.5-flash")
        self.assertEqual(self.run_cli("two", GEMINI_BRIDGE_MONTHLY_USD="0.001").returncode, 3)

    def test_price_override(self):
        with open(self.path("prices.json"), "w") as f:
            json.dump({"my-model": [10, 20]}, f)
        self.run_cli("hi", "-m", "my-model")
        with open(self.path("usage.json")) as f:
            self.assertAlmostEqual(list(json.load(f)["months"].values())[0]["usd"], 0.03)

    def test_guards_send_nothing(self):
        self.assertEqual(self.run_cli("--confidential", "secret").returncode, 2)
        self.assertEqual(self.run_cli("-m", "gemini-2.5-pro", "hi").returncode, 2)
        self.assertEqual(self.run_cli(stdin="").returncode, 2)
        self.assertEqual(FakeGemini.requests, [])
        self.assertEqual(self.run_cli("--confidential", "secret", GEMINI_BRIDGE_TIER="paid").returncode, 0)
        self.assertEqual(self.run_cli("-m", "gemini-2.5-pro", "--allow-pro", "hi").returncode, 0)

    def test_missing_key(self):
        r = self.run_cli("hi", GEMINI_API_KEY="")
        self.assertEqual(r.returncode, 2)
        self.assertIn("No API key", r.stderr)

    def test_out_file_json_flag_and_quiet(self):
        r = self.run_cli("hi", "--json", "-q", "-o", self.path("a.txt"))
        self.assertEqual(r.stderr, "")
        with open(self.path("a.txt")) as f:
            self.assertEqual(f.read(), "answer 1")
        self.assertEqual(FakeGemini.requests[0]["body"]["generationConfig"]["responseMimeType"], "application/json")

    def test_korean_messages(self):
        r = self.run_cli("--confidential", "x", GEMINI_BRIDGE_LANG="ko")
        self.assertIn("무료 키", r.stderr)

    def test_list_models(self):
        out = self.run_cli("--list-models").stdout
        self.assertIn("gemini-test", out)
        self.assertNotIn("embed-test", out)


if __name__ == "__main__":
    unittest.main()
