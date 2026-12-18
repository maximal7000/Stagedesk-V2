import json
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from stagedesk_agent import proxy as proxy_module
from stagedesk_agent.config import Config
from stagedesk_agent.kiosk import PAC_URL, Kiosk
from stagedesk_agent.local_pages import LocalPages
from stagedesk_agent.proxy import Proxy, normalize, parse
from stagedesk_agent.runner import RunResult
from stagedesk_agent.updater import UPDATE_CMD, UPGRADE_CMD, Updater
from tests.fakes import FakeRunner, make_paths


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class ParseTests(unittest.TestCase):
    def test_valid_forms(self):
        self.assertEqual(parse("http://webcache:3128/"), ("webcache", 3128))
        self.assertEqual(parse("http://10.0.0.1:8080"), ("10.0.0.1", 8080))
        self.assertEqual(normalize(" http://webcache:3128/ "), "http://webcache:3128")

    def test_empty_means_none(self):
        self.assertEqual(normalize(""), "")
        self.assertEqual(normalize(None), "")
        self.assertEqual(normalize("  "), "")

    def test_invalid_forms(self):
        for value in ("webcache:3128", "https://webcache:3128", "http://user:pw@webcache:3128",
                      "http://webcache", "http://webcache:0", "http://webcache:70000",
                      "http://webcache:3128/path", "http://web cache:3128", "http://-x:1", 3128):
            self.assertIsNone(normalize(value), value)


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.reachable = True
        self.probes = []
        self.clock = Clock()

        def probe(host, port):
            self.probes.append((host, port))
            return self.reachable
        self.proxy = Proxy(probe=probe, clock=self.clock, interval=60)

    def test_no_proxy_never_probes(self):
        self.assertIsNone(self.proxy.active())
        self.assertEqual(self.proxy.websocket_options(), {})
        self.assertEqual(self.proxy.apt_options(), [])
        self.assertEqual(self.probes, [])
        self.assertEqual(self.proxy.status(), {"configured": None, "active": False})

    def test_used_while_reachable_and_checked_once_per_interval(self):
        self.proxy.configure("http://webcache:3128/")
        self.assertEqual(self.proxy.active(), "http://webcache:3128")
        self.assertEqual(self.proxy.websocket_options(),
                         {"http_proxy_host": "webcache", "http_proxy_port": 3128, "proxy_type": "http"})
        self.assertEqual(self.proxy.apt_options(), ["-o", "Acquire::http::Proxy=http://webcache:3128",
                                                    "-o", "Acquire::https::Proxy=http://webcache:3128"])
        self.assertEqual(self.probes, [("webcache", 3128)])

    def test_unreachable_goes_direct_and_rechecks_later(self):
        self.reachable = False
        self.proxy.configure("http://webcache:3128")
        self.assertIsNone(self.proxy.active())
        self.assertEqual(self.proxy.status(), {"configured": "http://webcache:3128", "active": False})
        self.reachable = True
        self.clock.now = 30
        self.assertIsNone(self.proxy.active())  # still within the interval
        self.clock.now = 61
        self.assertEqual(self.proxy.active(), "http://webcache:3128")

    def test_new_url_is_checked_at_once(self):
        self.proxy.configure("http://webcache:3128")
        self.proxy.active()
        self.proxy.configure("http://other:8080")
        self.assertEqual(self.proxy.active(), "http://other:8080")
        self.assertEqual(self.probes, [("webcache", 3128), ("other", 8080)])

    def test_malformed_value_counts_as_none(self):
        self.proxy.configure("http://webcache:3128")
        with self.assertLogs("stagedesk_agent.proxy", "WARNING"):
            self.proxy.configure("webcache:3128")
        self.assertEqual(self.proxy.url, "")
        self.assertIsNone(self.proxy.active())

    def test_pac(self):
        self.assertIn('return "DIRECT"', self.proxy.pac())
        self.proxy.configure("http://webcache:3128")
        pac = self.proxy.pac()
        self.assertIn('return "PROXY webcache:3128; DIRECT";', pac)
        self.assertIn('shExpMatch(host, "127.*")', pac)


class FakeProxyHandler(BaseHTTPRequestHandler):
    """Answers plain HTTP requests the way a forward proxy receives them (absolute URL)."""
    seen = []

    def do_POST(self):
        FakeProxyHandler.seen.append(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        body = b'{"via": "proxy"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class UrlopenTests(unittest.TestCase):
    def setUp(self):
        FakeProxyHandler.seen = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeProxyHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def test_request_goes_through_reachable_proxy(self):
        proxy = Proxy()
        proxy.configure(f"http://127.0.0.1:{self.port}")
        request = urllib.request.Request("http://stagedesk.example/api/x", data=b"{}", method="POST")
        with proxy.urlopen(request, timeout=5) as response:
            self.assertEqual(json.loads(response.read()), {"via": "proxy"})
        self.assertEqual(FakeProxyHandler.seen, ["http://stagedesk.example/api/x"])

    def test_environment_proxy_is_ignored_without_config(self):
        proxy = Proxy()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/direct", data=b"{}", method="POST")
        with mock.patch.dict("os.environ", {"http_proxy": "http://127.0.0.1:9"}):
            with proxy.urlopen(request, timeout=5) as response:
                response.read()
        self.assertEqual(FakeProxyHandler.seen, ["/direct"])


class ProxyUseTests(unittest.TestCase):
    def setUp(self):
        self.paths = make_paths(self)
        self.proxy = Proxy(probe=lambda host, port: True)
        patcher = mock.patch.object(proxy_module, "PROXY", self.proxy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_apt_commands_get_proxy_options(self):
        import stagedesk_agent.updater as updater_module
        with mock.patch.object(updater_module, "PROXY", self.proxy):
            self.proxy.configure("http://webcache:3128")
            runner = FakeRunner({})
            updater = Updater(self.paths, runner, lambda msg: True, gate_timeout=0.05)
            updater.run(manual=True)
        options = ("-o", "Acquire::http::Proxy=http://webcache:3128", "-o", "Acquire::https::Proxy=http://webcache:3128")
        update = [c[0] for c in runner.calls if "update" in c[0]][0]
        self.assertEqual(update, ("apt-get",) + options + UPDATE_CMD[1:])
        upgrade = [c[0] for c in runner.calls if "full-upgrade" in c[0]][0]
        at = UPGRADE_CMD.index("apt-get") + 1
        self.assertEqual(upgrade, UPGRADE_CMD[:at] + options + UPGRADE_CMD[at:])
        dpkg = [c[0] for c in runner.calls if c[0][2:3] == ("dpkg",)][0]
        self.assertNotIn("-o", dpkg[:4])

    def test_kiosk_policy_and_env_follow_proxy(self):
        kiosk = Kiosk(FakeRunner({}), self.paths)
        kiosk.ensure_browser_policy()
        self.assertNotIn("ProxySettings", json.loads(self.paths.browser_policy.read_text()))
        kiosk.set_proxy("http://webcache:3128")
        self.assertTrue(kiosk.ensure_browser_policy())
        policy = json.loads(self.paths.browser_policy.read_text())
        self.assertEqual(policy["ProxySettings"], {"ProxyMode": "pac_script", "ProxyPacUrl": PAC_URL})
        kiosk.apply("https://x/a")
        self.assertEqual(self.paths.kiosk_env.read_text(),
                         "KIOSK_URL=https://x/a\nKIOSK_PROXY=http://webcache:3128\n")
        kiosk.set_proxy("")
        self.assertTrue(kiosk.ensure_browser_policy())
        self.assertNotIn("ProxySettings", json.loads(self.paths.browser_policy.read_text()))

    def test_local_pages_serve_pac(self):
        self.proxy.configure("http://webcache:3128")
        pages = LocalPages(port=0, pac=self.proxy.pac)
        pages.start()
        self.addCleanup(pages.stop)
        with urllib.request.urlopen(f"http://127.0.0.1:{pages.port}/proxy.pac", timeout=5) as response:
            self.assertIn("application/x-ns-proxy-autoconfig", response.headers["Content-Type"])
            self.assertIn("PROXY webcache:3128; DIRECT", response.read().decode())

    def test_hello_null_keeps_local_proxy(self):
        cfg = Config.load(self.paths)
        self.assertEqual(cfg.proxy, "")
        cfg.apply_hello({"type": "hello", "proxy": "http://webcache:3128"})
        cfg.apply_hello({"type": "hello", "proxy": None})
        self.assertEqual(Config.load(self.paths).proxy, "http://webcache:3128")
        cfg.apply_hello({"type": "hello", "proxy": ""})
        self.assertEqual(Config.load(self.paths).proxy, "")

    def test_hello_with_proxy_restarts_kiosk_with_policy(self):
        import stagedesk_agent.agent as agent_module
        from stagedesk_agent.agent import Agent
        from tests.test_agent import FakePages
        runner = FakeRunner({})
        cfg = Config.load(self.paths)
        with mock.patch.object(agent_module, "PROXY", self.proxy):
            agent = Agent(cfg, FakePages(), runner=runner, kiosk=Kiosk(runner, self.paths))
            agent.on_message({"type": "hello", "kiosk_url": "https://x/m"})
            agent.on_message({"type": "hello", "kiosk_url": "https://x/m", "proxy": "http://webcache:3128"})
        restart = (("systemctl", "restart", "stagedesk-kiosk"), None)
        self.assertEqual(runner.calls.count(restart), 2)
        self.assertIn("KIOSK_PROXY=http://webcache:3128", self.paths.kiosk_env.read_text())
        self.assertIn("ProxySettings", json.loads(self.paths.browser_policy.read_text()))

    def test_websocket_goes_through_proxy(self):
        import sys
        import types
        from stagedesk_agent import connection
        calls = []
        fake = types.SimpleNamespace(create_connection=lambda url, **kw: calls.append((url, kw)))
        self.proxy.configure("http://webcache:3128")
        with mock.patch.dict(sys.modules, {"websocket": fake}), mock.patch.object(connection, "PROXY", self.proxy):
            connection.WebsocketTransport("wss://s/ws/signage/pi/a/", {"Authorization": "Bearer t"})
        self.assertEqual(calls[0][1]["http_proxy_host"], "webcache")
        self.assertEqual(calls[0][1]["http_proxy_port"], 3128)
        self.assertEqual(calls[0][1]["proxy_type"], "http")


if __name__ == "__main__":
    unittest.main()
