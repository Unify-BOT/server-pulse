import argparse
import datetime as dt
from unittest.mock import patch
import http.client
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server_pulse import (Collector, FixtureCollector, LocalServer, Monitor,
                          arguments, assess, parse_check, parse_process, probe, rates, unique)


class ValidationTests(unittest.TestCase):
    def test_parse_check(self):
        self.assertEqual(parse_check("DB=tcp://127.0.0.1:5432"), ("DB", ("tcp", 5432, "")))
        self.assertEqual(parse_check("API=http://127.0.0.1:8080/health"), ("API", ("http", 8080, "/health")))

    def test_invalid_targets(self):
        for x in ["x=http://example.test:80/health", "x=http://localhost:8080/health",
                  "x=http://127.0.0.1:80/secret", "x=http://user@127.0.0.1:80/health",
                  "x=http://127.0.0.1:80/health?a=x", "x=http://127.0.0.1:80/health#x",
                  "x=tcp://127.0.0.1:0", "x=tcp://127.0.0.1:1/anything",
                  "x=http://[::1]:80/health", "x=https://127.0.0.1:443/health"]:
            with self.subTest(x=x), self.assertRaises(argparse.ArgumentTypeError):
                parse_check(x)

    def test_process(self):
        self.assertEqual(parse_process("Worker=222"), ("Worker", 222))
        for x in ["bad=0", "bad=-1", "bad=123456789012", "bad=name", "<bad>=1"]:
            with self.subTest(x=x), self.assertRaises(argparse.ArgumentTypeError):
                parse_process(x)

    def test_limits(self):
        with self.assertRaises(ValueError): unique([("x", 1), ("x", 2)])
        with self.assertRaises(ValueError): unique([(str(i), i) for i in range(9)])
        self.assertEqual(arguments(["--fixture"]).history, 720)

    def test_rates_initial_and_reset(self):
        self.assertEqual(rates(None, (1, 2), 1), (None, None))
        self.assertEqual(rates((20, 20), (50, 10), 2), (15, None))
        self.assertEqual(rates((20, 20), (50, 10), 0), (None, None))

    def test_status(self):
        sample = FixtureCollector().collect()
        sample["cpu_percent"] = None
        self.assertEqual(assess(sample)[0], "unknown")
        sample["cpu_percent"] = 85
        self.assertEqual(assess(sample)[0], "warning")
        sample["disk_percent"] = 96
        self.assertEqual(assess(sample)[0], "critical")
        sample["disk_percent"] = 66
        sample["checks"][0]["status"] = "offline"
        self.assertEqual(assess(sample)[0], "critical")

    def test_history_bounded_and_stale(self):
        class Broken:
            def collect(self):
                raise RuntimeError("synthetic")
        monitor = Monitor(FixtureCollector(), 2, 12, 80, 95, "fixture")
        self.assertTrue(monitor.data()["stale"])
        for _ in range(30): monitor.sample()
        self.assertEqual(len(monitor.data()["history"]), 12)
        self.assertFalse(monitor.data()["stale"])
        monitor.collector = Broken()
        monitor.sample()
        self.assertTrue(monitor.data()["stale"])
        self.assertEqual(len(monitor.data()["history"]), 12)


class HistoryTests(unittest.TestCase):
    def test_freshness_constant_time_and_no_data_call(self):
        monitor = Monitor(FixtureCollector(), 2, 12, 80, 95, "fixture")
        self.assertTrue(monitor.is_stale())
        monitor.sample()
        with patch.object(monitor, "data", side_effect=AssertionError("history scanned")):
            self.assertFalse(monitor.is_stale())
        monitor.error = True
        self.assertTrue(monitor.is_stale())

    def test_nonmonotonic_clock_and_window(self):
        now = dt.datetime.now(dt.timezone.utc)
        class HistoryFixture(FixtureCollector):
            def collect(self):
                d = super().collect()
                d["timestamp"] = (now - dt.timedelta(seconds=[20, 1800, 10][self.index-1])).isoformat()
                return d
        monitor = Monitor(HistoryFixture(), 2, 12, 80, 95, "fixture")
        for _ in range(3):
            monitor.sample()
        history = monitor.data(1)["history"]
        self.assertEqual(len(history), 2)
        self.assertEqual([row["cpu_percent"] for row in history], [25, 27])
        history[0]["cpu_percent"] = 99
        self.assertEqual(monitor.data(1)["history"][0]["cpu_percent"], 25)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor(FixtureCollector(), 2, 12, 80, 95, "fixture")
        self.server = LocalServer(0, self.monitor)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def call(self, path, headers=None, method="GET"):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request(method, path, headers=headers or {})
            reply = connection.getresponse()
            return reply.status, dict(reply.getheaders()), reply.read()
        finally:
            connection.close()

    def test_health_and_snapshot(self):
        self.assertEqual(self.call("/api/health")[0], 503)
        self.monitor.sample()
        self.assertEqual(self.call("/api/health")[0], 200)
        status, headers, raw = self.call("/api/snapshot?minutes=15")
        data = json.loads(raw)
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "fixture")
        self.assertEqual(data["snapshot"]["status"], "normal")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_host_origin_and_methods(self):
        for headers in [{"Host":"evil.example"}, {"Origin":"https://evil.example"},
                        {"Sec-Fetch-Site":"cross-site"}]:
            status, _, raw = self.call("/api/snapshot", headers)
            self.assertEqual(status, 403)
            self.assertIn("アクセスできません", json.loads(raw)["message"])
        for method in ["POST","PUT","DELETE","PATCH","OPTIONS"]:
            self.assertEqual(self.call("/api/snapshot", method=method)[0], 405)
        self.assertIsNone(self.monitor.latest)

    def test_static_allowlist_and_parameter_validation(self):
        for path in ["/", "/app.js", "/demo.js", "/style.css", "/favicon.svg"]:
            self.assertEqual(self.call(path)[0], 200)
            self.assertEqual(self.call(path, method="HEAD")[2], b"")
        for path in ["/.env","/README.md","/../server_pulse.py","/%2e%2e/README.md"]:
            self.assertEqual(self.call(path)[0], 404)
        for path in ["/api/snapshot?minutes=0","/api/snapshot?minutes=1441",
                     "/api/snapshot?minutes=x","/api/snapshot?unrecognized=1",
                     "/api/snapshot?minutes=15&minutes=60"]:
            self.assertEqual(self.call(path)[0], 400)


class ProbeTests(unittest.TestCase):
    def test_loopback_probe_no_redirect(self):
        calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                calls.append(self.path)
                self.send_response(302 if self.path == "/health" else 200)
                self.send_header("Location", "/ready")
                self.end_headers()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            port = server.server_port
            self.assertEqual(probe(("http", port, "/health"))["status"], "offline")
            self.assertEqual(calls, ["/health"])
            self.assertEqual(probe(("http", port, "/ready"))["status"], "online")
            self.assertEqual(probe(("tcp", port, ""))["status"], "online")
        finally:
            server.shutdown()
            server.server_close()
            worker.join(2)


class CLITests(unittest.TestCase):
    def test_japanese_help_and_error(self):
        base = [sys.executable, "-X", "utf8", "-B", "server_pulse.py"]
        help_result = subprocess.run(base+["--help"], capture_output=True,
                                     encoding="utf-8", timeout=10)
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("使い方", help_result.stdout)
        self.assertIn("設定項目", help_result.stdout)
        self.assertIn("架空データ", help_result.stdout)
        error = subprocess.run(base+["--port","bad"], capture_output=True,
                               encoding="utf-8", timeout=10)
        self.assertEqual(error.returncode, 2)
        self.assertIn("入力エラー", error.stderr)
        self.assertIn("整数を指定", error.stderr)
        self.assertNotIn("invalid int", error.stderr)

    def test_actual_fixture_cli_entry_point(self):
        result = subprocess.run([sys.executable, "-B", "server_pulse.py", "--fixture", "--once"],
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0)
        data=json.loads(result.stdout)
        self.assertEqual(data["mode"], "fixture")
        self.assertEqual(data["snapshot"]["checks"][0]["name"], "サンプル API")


if __name__ == "__main__":
    unittest.main()
