"""Server Pulse: a bounded, loopback-only system monitor."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import http.client
import json
import math
import pathlib
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

VERSION = "1.1.0"
ROOT = pathlib.Path(__file__).resolve().parent
LABEL = re.compile(r"^[\w .-]{1,32}$", re.UNICODE)
HEALTH_PATHS = {"/health", "/healthz", "/ready", "/readyz", "/api/health", "/status"}
STATIC_FILES = {"/": ("index.html", "text/html; charset=utf-8"),
                "/index.html": ("index.html", "text/html; charset=utf-8"),
                "/style.css": ("style.css", "text/css; charset=utf-8"),
                "/app.js": ("app.js", "application/javascript; charset=utf-8"),
                "/demo.js": ("demo.js", "application/javascript; charset=utf-8"),
                "/favicon.svg": ("favicon.svg", "image/svg+xml")}


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_label(value):
    label, sep, target = value.partition("=")
    if not sep or not LABEL.fullmatch(label) or not target:
        raise argparse.ArgumentTypeError("表示名=値 の形式で指定してください（表示名は1～32文字、文字・数字・空白・._- のみ）")
    return label, target


def parse_process(value):
    label, raw = parse_label(value)
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 10 or not 1 <= int(raw) <= 2**31 - 1:
        raise argparse.ArgumentTypeError("表示名=PID の形式で指定してください（PIDは正の整数）")
    return label, int(raw)


def parse_check(value):
    """Only explicit TCP / HTTP targets on IPv4 loopback. No redirects / DNS / proxies."""
    label, raw = parse_label(value)
    try:
        url = urlsplit(raw)
        port = url.port
        valid = (url.scheme in {"tcp", "http"} and url.netloc == f"127.0.0.1:{port}"
                 and port is not None and 1 <= port <= 65535 and not url.query and not url.fragment)
        valid = valid and ((url.scheme == "tcp" and not url.path) or
                           (url.scheme == "http" and url.path in HEALTH_PATHS))
        if not valid:
            raise ValueError("target")
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "表示名=tcp://127.0.0.1:ポート または 表示名=http://127.0.0.1:ポート/health の形式で指定してください"
        ) from error
    return label, (url.scheme, port, url.path)


def unique(items, maximum=8):
    if len(items) > maximum or len({label for label, _ in items}) != len(items):
        raise ValueError(f"各項目は重複しない表示名で最大{maximum}件までです")
    return dict(items)


def finite_pct(n):
    if n is None or not math.isfinite(n):
        return None
    return round(max(0.0, min(100.0, n)), 1)


def rates(before, after, elapsed):
    """Calculate traffic rates; unknown on initial sample, invalid interval or counter reset."""
    if before is None or after is None or elapsed <= 0:
        return None, None
    return tuple(round((b - a) / elapsed) if b >= a else None
                 for a, b in zip(before, after))


def probe(target, timeout=0.7):
    scheme, port, path = target
    start = time.monotonic()
    try:
        if scheme == "tcp":
            with socket.create_connection(("127.0.0.1", port), timeout=timeout):
                ok = True
        else:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
            try:
                connection.request("GET", path, headers={"Connection": "close"})
                reply = connection.getresponse()
                # No response body recorded; never follow redirects.
                ok = 200 <= reply.status < 300
                reply.close()
            finally:
                connection.close()
        return {"status": "online" if ok else "offline",
                "latency_ms": round((time.monotonic() - start) * 1000, 1)}
    except (OSError, http.client.HTTPException):
        return {"status": "offline", "latency_ms": None}


class Collector:
    """Samples public aggregates only. Selected process labels, never PID/name/path."""
    def __init__(self, disk, processes=None, checks=None, lib=None, check_fn=probe):
        if lib is None:
            import psutil as lib
        self.lib = lib
        self.disk = disk
        self.processes = {}
        self.checks = checks or {}
        self.check_fn = check_fn
        self.previous_network = None
        self.previous_time = None
        self.primed = False
        for name, pid in (processes or {}).items():
            # Bind to the process identity at startup, not a later reused PID.
            try:
                process = lib.Process(pid)
                self.processes[name] = (process, process.create_time())
            except (lib.Error, OSError):
                self.processes[name] = None

    def _safe(self, function):
        try:
            return function()
        except (self.lib.Error, OSError, ValueError):
            return None

    def collect(self):
        lib = self.lib
        now = time.monotonic()
        first = not self.primed
        cpu = self._safe(lambda: lib.cpu_percent(interval=None))
        self.primed = True
        mem = self._safe(lib.virtual_memory)
        disk = self._safe(lambda: lib.disk_usage(self.disk))
        counters = self._safe(lambda: lib.net_io_counters(nowrap=False))
        net = (counters.bytes_recv, counters.bytes_sent) if counters else None
        down, up = rates(self.previous_network, net,
                         now - self.previous_time if self.previous_time is not None else 0)
        self.previous_network, self.previous_time = net, now
        uptime = self._safe(lambda: max(0, int(time.time() - lib.boot_time())))
        rss = self._safe(lambda: lib.Process().memory_info().rss)
        services = []
        for name, handle in self.processes.items():
            def read():
                if handle is None:
                    return None
                process, born = handle
                if not process.is_running() or process.create_time() != born:
                    return None
                return process.memory_info().rss
            services.append({"name": name, "rss_bytes": self._safe(read)})
        health = [{"name": name, **self.check_fn(target)} for name, target in self.checks.items()]
        return {"timestamp": timestamp(), "cpu_percent": None if first else finite_pct(cpu),
                "memory_percent": finite_pct(mem.percent) if mem else None,
                "memory_used_bytes": mem.total - mem.available if mem else None,
                "memory_total_bytes": mem.total if mem else None,
                "disk_percent": finite_pct(disk.percent) if disk else None,
                "disk_used_bytes": disk.used if disk else None,
                "disk_total_bytes": disk.total if disk else None,
                "rx_bytes_per_sec": down, "tx_bytes_per_sec": up,
                "uptime_seconds": uptime, "agent_rss_bytes": rss,
                "processes": services, "checks": health}


class FixtureCollector:
    """Deterministic, synthetic input for tests and the local demo."""
    def __init__(self):
        self.index = 0

    def collect(self):
        self.index += 1
        t = self.index
        return {"timestamp": timestamp(), "cpu_percent": 24 + t % 6,
                "memory_percent": 48.5, "memory_used_bytes": 4_166_044_544,
                "memory_total_bytes": 8_589_934_592, "disk_percent": 66.0,
                "disk_used_bytes": 66_000_000_000, "disk_total_bytes": 100_000_000_000,
                "rx_bytes_per_sec": 120_000 + 500*t, "tx_bytes_per_sec": 36_000,
                "uptime_seconds": 42_000+t, "agent_rss_bytes": 24_117_248,
                "checks": [{"name": "サンプル API", "status": "online", "latency_ms": 7.4}],
                "processes": [{"name": "サンプル実行処理", "rss_bytes": 75_497_472}]}


def assess(snapshot, warn=80, critical=95):
    alerts = []
    for field, label in (("cpu_percent", "cpu"), ("memory_percent", "memory"), ("disk_percent", "disk")):
        value = snapshot[field]
        level = ("unknown" if value is None else "critical" if value >= critical
                 else "warning" if value >= warn else "normal")
        if level != "normal":
            alerts.append({"level": level, "metric": label, "value": value})
    for check in snapshot["checks"]:
        if check["status"] != "online":
            alerts.append({"level": "critical", "metric": check["name"], "value": None})
    levels = {alert["level"] for alert in alerts}
    status = next((tier for tier in ("critical", "warning", "unknown") if tier in levels), "normal")
    return status, alerts


class Monitor:
    def __init__(self, collector, interval, capacity, warn, critical, mode="live"):
        self.collector, self.interval = collector, interval
        self.capacity, self.warn, self.critical = capacity, warn, critical
        self.mode = mode
        self.history = collections.deque(maxlen=capacity)
        self.latest = None
        self.last_sample = None
        self.error = False
        self.lock = threading.Lock()
        self.stop = threading.Event()

    def sample(self):
        try:
            new = self.collector.collect()
        except Exception:  # Last successful sample remains available but never called healthy while stale.
            with self.lock:
                self.error = True
            return
        state, alerts = assess(new, self.warn, self.critical)
        with self.lock:
            self.latest = {**new, "status": state, "alerts": alerts}
            self.last_sample = time.monotonic()
            # Parse once per sample, not once per sample per HTTP request.
            epoch = dt.datetime.fromisoformat(new["timestamp"]).timestamp()
            self.history.append((epoch, {k: new[k] for k in (
                "timestamp", "cpu_percent", "memory_percent", "disk_percent",
                "rx_bytes_per_sec", "tx_bytes_per_sec")}))
            self.error = False

    def run(self):
        while not self.stop.is_set():
            self.sample()
            self.stop.wait(self.interval)

    def _stale_locked(self):
        return (self.latest is None or self.error or
                time.monotonic() - self.last_sample > max(3*self.interval, 25))

    def is_stale(self):
        # Health is constant-time even when the ring buffer is full.
        with self.lock:
            return self._stale_locked()

    def data(self, minutes=60):
        cutoff = time.time() - minutes * 60
        with self.lock:
            stale = self._stale_locked()
            # Compare pre-parsed numeric epochs. Keep the original sampling order
            # even if a system clock adjustment makes timestamps nonmonotonic.
            history = [sample.copy() for epoch, sample in self.history if epoch >= cutoff]
            return {"schema": 1, "mode": self.mode, "interval_seconds": self.interval,
                    "capacity": self.capacity, "thresholds": {"warning": self.warn, "critical": self.critical},
                    "stale": stale, "snapshot": self.latest, "history": history}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, port, monitor):
        self.monitor = monitor
        # Bound worker count protects against repeated connections on localhost.
        self.slots = threading.BoundedSemaphore(12)
        super().__init__(("127.0.0.1", port), Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            request.settimeout(3)
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "ServerPulse"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        # Deliberately do not log clients, request paths or probes.
        pass

    def headers_for(self, code, content_type, size):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()

    def send_body(self, code, mime, body, head=False):
        self.headers_for(code, mime, len(body))
        if not head:
            self.wfile.write(body)

    def json_body(self, code, obj, head=False):
        if "error" in obj:
            messages = {
                "read_only": "このツールは読み取り専用です。",
                "forbidden": "この端末以外からはアクセスできません。",
                "request_too_long": "リクエストが長すぎます。",
                "invalid_path": "指定されたパスが正しくありません。",
                "minutes_1_to_1440": "期間は1分から1440分の範囲で指定してください。",
                "not_found": "指定されたページやデータが見つかりません。",
            }
            obj = {**obj, "message": messages.get(obj["error"], "リクエストを処理できませんでした。")}
        self.send_body(code, "application/json; charset=utf-8",
                       json.dumps(obj, ensure_ascii=False, allow_nan=False).encode(), head)

    def allowed(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.server.server_port == 80:
            valid_hosts = {host, "127.0.0.1"}
        else:
            valid_hosts = {host}
        if self.headers.get_all("Host", []) not in [[v] for v in valid_hosts]:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{host}" and not (
            self.server.server_port == 80 and origin == "http://127.0.0.1"
        ):
            return False
        return self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")

    def do_HEAD(self):
        self.route(head=True)

    def do_GET(self):
        self.route()

    def do_POST(self):
        self.json_body(405, {"error": "read_only"})

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_POST

    def route(self, head=False):
        if not self.allowed():
            return self.json_body(403, {"error": "forbidden"}, head)
        if len(self.path) > 1024:
            return self.json_body(414, {"error": "request_too_long"}, head)
        try:
            url = urlsplit(self.path)
        except ValueError:
            return self.json_body(400, {"error": "invalid_path"}, head)
        if url.netloc or url.scheme or url.fragment:
            return self.json_body(400, {"error": "invalid_path"}, head)
        if url.path in STATIC_FILES and not url.query:
            filename, mime = STATIC_FILES[url.path]
            return self.send_body(200, mime, (ROOT / filename).read_bytes(), head)
        if url.path == "/api/health" and not url.query:
            stale = self.server.monitor.is_stale()
            return self.json_body(503 if stale else 200, {"ok": not stale}, head)
        if url.path == "/api/snapshot":
            try:
                query = parse_qs(url.query, keep_blank_values=True, max_num_fields=2)
                if set(query) - {"minutes"} or len(query.get("minutes", ["60"])) != 1:
                    raise ValueError
                minute_text = query.get("minutes", ["60"])[0]
                if not minute_text.isascii() or not minute_text.isdecimal() or len(minute_text) > 4:
                    raise ValueError
                minutes = int(minute_text)
                if not 1 <= minutes <= 1440:
                    raise ValueError
            except ValueError:
                return self.json_body(400, {"error": "minutes_1_to_1440"}, head)
            data = self.server.monitor.data(minutes)
            return self.json_body(200, data, head)
        return self.json_body(404, {"error": "not_found"}, head)


class JapaneseArgumentParser(argparse.ArgumentParser):
    """The public CLI stays understandable on Japanese Windows and Linux."""
    def format_help(self):
        return super().format_help().replace("usage:", "使い方:", 1)

    def format_usage(self):
        return super().format_usage().replace("usage:", "使い方:", 1)

    def error(self, message):
        # Do not print arbitrary user-supplied values back to the console.
        if message.startswith("unrecognized arguments:"):
            message = "指定されたオプションがありません。設定項目を確認してください。"
        elif message.startswith("argument "):
            name, sep, detail = message.partition(": ")
            name = name.removeprefix("argument ")
            if not sep or "invalid int value" in detail:
                detail = "整数を指定してください。"
            elif "expected one argument" in detail:
                detail = "値を指定してください。"
            elif not any(ord(c) > 127 for c in detail):
                detail = "設定値が正しくありません。"
            message = name + ": " + detail
        self.print_usage(sys.stderr)
        self.exit(2, "入力エラー: " + message + "\n")


def arguments(argv=None):
    parser = JapaneseArgumentParser(add_help=False, usage="%(prog)s [設定項目]", description="Server Pulse（サーバー監視）: この端末専用の読み取り専用ツール")
    parser._optionals.title = "設定項目"
    parser.add_argument("-h", "--help", action="help", help="この説明を表示して終了")
    parser.add_argument("--port", metavar="番号", type=int, default=8788, help="接続ポート（0で空きポートを自動選択、既定8788）")
    parser.add_argument("--interval", metavar="秒", type=int, default=5, help="収集後の待機時間（2～60秒、既定5秒）")
    parser.add_argument("--history", metavar="件数", type=int, default=720, help="メモリ内に保持する履歴（12～3600件、既定720件）")
    parser.add_argument("--disk", metavar="パス", default=str(pathlib.Path.cwd().anchor), help="端末内のファイルシステムのパス")
    parser.add_argument("--process", metavar="表示名=PID", type=parse_process, action="append", default=[], help="監視するプロセスを 表示名=PID で指定（最大8件）")
    parser.add_argument("--check", metavar="表示名=URL", type=parse_check, action="append", default=[], help="確認先を 表示名=http://127.0.0.1:ポート/health 等で指定（最大8件）")
    parser.add_argument("--warn", metavar="割合", type=int, default=80, help="注意とする使用率（既定80パーセント）")
    parser.add_argument("--critical", metavar="割合", type=int, default=95, help="要確認とする使用率（既定95パーセント）")
    parser.add_argument("--fixture", action="store_true", help="架空データで実行（端末の実データは取得しない）")
    parser.add_argument("--once", action="store_true", help="計測結果をJSONで1回出力（HTTPサーバーを起動しない）")
    opts = parser.parse_args(argv)
    try:
        if not (0 <= opts.port <= 65535 and 2 <= opts.interval <= 60 and 12 <= opts.history <= 3600
                and 1 <= opts.warn < opts.critical <= 100):
            raise ValueError("ポート番号、収集間隔、履歴件数、または閾値の指定が範囲外です")
        opts.process = unique(opts.process)
        opts.check = unique(opts.check)
        if opts.fixture and (opts.check or opts.process):
            raise ValueError("模擬モードではプロセスやチェック先を指定できません")
        # Do not probe UNC/network paths. The operator must select a local mount.
        if opts.disk.startswith(("\\\\", "//")):
            raise ValueError("ディスクは端末内のファイルシステムを指定してください")
    except ValueError as e:
        parser.error(str(e))
    return opts


def main(argv=None):
    opts = arguments(argv)
    try:
        collector = FixtureCollector() if opts.fixture else Collector(
            opts.disk, processes=opts.process, checks=opts.check)
    except ImportError:
        raise SystemExit("必要なライブラリをインストールしてください: python -m pip install -r requirements.txt")
    monitor = Monitor(collector, opts.interval, opts.history, opts.warn, opts.critical,
                      mode="fixture" if opts.fixture else "live")
    if opts.once:
        monitor.sample()
        if not opts.fixture:
            # First CPU/network snapshot is warm-up; take a second measurement.
            time.sleep(1)
            monitor.sample()
        data = monitor.data()
        print(json.dumps(data, ensure_ascii=True, allow_nan=False))
        return 1 if data["stale"] else 0
    server = LocalServer(opts.port, monitor)
    worker = threading.Thread(target=monitor.run, daemon=True)
    worker.start()
    mode_name = "架空データ" if opts.fixture else "この端末を監視中"
    print(f"Server Pulse {VERSION}: http://127.0.0.1:{server.server_port}/ ({mode_name})",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        monitor.stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
