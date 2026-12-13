import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from src import check_parking_redirects as checker


class _Handler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self._respond(send_body=False)

    def do_GET(self):
        self._respond(send_body=True)

    def _respond(self, send_body):
        headers = {}
        status = 200
        if self.path.startswith("/chain/"):
            remaining = int(self.path.rsplit("/", 1)[1])
            if remaining:
                status = 301
                headers["Location"] = f"/chain/{remaining - 1}"
        elif self.path == "/needs-cookie" and "seen=1" not in self.headers.get("Cookie", ""):
            status = 302
            headers["Location"] = "/needs-cookie"
            headers["Set-Cookie"] = "seen=1"
        elif self.path == "/parked":
            headers["Permissions-Policy"] = 'ch-ua=(self "https://*.parklogic.com")'

        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if send_body:
            self.wfile.write(b"<title>Portfolio</title>")

    def log_message(self, *args):
        pass


class CheckUrlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def check(self, path):
        return checker.check_url(self.base + path, timeout=5)

    def test_normal_page_is_ok(self):
        self.assertEqual(self.check("/")["status"], "ok")

    def test_short_redirect_chain_is_ok(self):
        self.assertEqual(self.check("/chain/3")["status"], "ok")

    def test_long_redirect_chain_is_flagged(self):
        result = self.check("/chain/13")
        self.assertEqual(result["status"], "ad")
        self.assertIn("too many redirects", result["reason"])

    def test_cookie_redirect_is_not_a_loop(self):
        self.assertEqual(self.check("/needs-cookie")["status"], "ok")

    def test_parking_header_on_same_domain_is_flagged(self):
        result = self.check("/parked")
        self.assertEqual(result["status"], "ad")
        self.assertIn("parklogic.com", result["reason"])


if __name__ == "__main__":
    unittest.main()
