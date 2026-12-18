import os
import shutil
import socket
import subprocess
import unittest

from stagedesk_agent import system_proxy
from stagedesk_agent.runner import RunResult
from tests.fakes import FakeRunner, make_paths

URL = "http://webcache:3128"


class SystemProxyTests(unittest.TestCase):
    def setUp(self):
        self.paths = make_paths(self)
        self.runner = FakeRunner()

    def file(self, parts):
        return self.paths.root.joinpath(*parts)

    def mode(self, parts):
        return oct(self.file(parts).stat().st_mode & 0o777)

    def test_writes_all_files_once(self):
        self.assertTrue(system_proxy.apply(self.paths, URL, self.runner))
        detect = self.file(system_proxy.DETECT).read_text()
        self.assertIn("/dev/tcp/webcache/3128", detect)
        self.assertIn("echo http://webcache:3128", detect)
        self.assertEqual(self.mode(system_proxy.DETECT), "0o755")
        apt = self.file(system_proxy.APT).read_text()
        self.assertIn('Acquire::http::Proxy-Auto-Detect "/usr/local/bin/stagedesk-proxy-detect";', apt)
        self.assertIn('Acquire::https::Proxy-Auto-Detect "/usr/local/bin/stagedesk-proxy-detect";', apt)
        self.assertIn("export http_proxy=", self.file(system_proxy.PROFILE).read_text())
        self.assertEqual(self.file(system_proxy.SUDOERS).read_text(), system_proxy.SUDOERS_TEXT)
        self.assertEqual(self.mode(system_proxy.SUDOERS), "0o440")
        self.assertEqual(self.runner.calls[0][0][:2], ("visudo", "-cf"))
        self.assertFalse(system_proxy.apply(self.paths, URL, self.runner))
        self.assertEqual(len(self.runner.calls), 1)  # unchanged: no second visudo

    def test_new_url_rewrites_detect(self):
        system_proxy.apply(self.paths, URL, self.runner)
        self.assertTrue(system_proxy.apply(self.paths, "http://other:8080", self.runner))
        self.assertIn("/dev/tcp/other/8080", self.file(system_proxy.DETECT).read_text())

    def test_empty_or_invalid_removes_everything(self):
        system_proxy.apply(self.paths, URL, self.runner)
        self.assertTrue(system_proxy.apply(self.paths, "", self.runner))
        for parts in (system_proxy.DETECT, system_proxy.APT, system_proxy.PROFILE, system_proxy.SUDOERS):
            self.assertFalse(self.file(parts).exists(), parts)
        self.assertFalse(system_proxy.apply(self.paths, "", self.runner))
        self.assertFalse(system_proxy.apply(self.paths, "webcache:3128", self.runner))

    def test_sudoers_rejected_by_visudo_stays_out(self):
        runner = FakeRunner()
        runner.run = lambda args, timeout=30, user=None, input=None: RunResult(1, "", "syntax error")
        with self.assertLogs("stagedesk_agent.system_proxy", "WARNING"):
            system_proxy.apply(self.paths, URL, runner)
        sudoers_dir = self.file(system_proxy.SUDOERS).parent
        self.assertEqual(os.listdir(sudoers_dir), [])
        self.assertTrue(self.file(system_proxy.APT).exists())

    @unittest.skipUnless(shutil.which("visudo"), "visudo missing")
    def test_sudoers_text_passes_real_visudo(self):
        path = self.paths.root / "sudoers-check"
        path.write_text(system_proxy.SUDOERS_TEXT)
        result = subprocess.run(["visudo", "-cf", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class DetectScriptTests(unittest.TestCase):
    """Runs the generated scripts with bash against a real listening and a closed port."""

    def setUp(self):
        self.paths = make_paths(self)
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen()
        self.addCleanup(self.server.close)
        self.port = self.server.getsockname()[1]

    def detect(self, port):
        url = f"http://127.0.0.1:{port}"
        system_proxy.apply(self.paths, url, FakeRunner())
        path = self.paths.root.joinpath(*system_proxy.DETECT)
        return path, subprocess.run([str(path)], capture_output=True, text=True, timeout=10).stdout.strip()

    def test_prints_proxy_while_it_answers(self):
        _, out = self.detect(self.port)
        self.assertEqual(out, f"http://127.0.0.1:{self.port}")

    def test_prints_direct_when_closed(self):
        closed = socket.socket()
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        closed.close()
        _, out = self.detect(port)
        self.assertEqual(out, "DIRECT")

    def test_login_shell_gets_proxy_variables(self):
        detect, _ = self.detect(self.port)
        profile = self.paths.root.joinpath(*system_proxy.PROFILE).read_text()
        profile = profile.replace("/usr/local/bin/stagedesk-proxy-detect", str(detect))
        clean = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}  # no proxy variables from outside
        script = profile + 'echo "${http_proxy:-none}|${no_proxy:-none}|${_stagedesk_proxy:-unset}"\n'
        out = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=10, env=clean).stdout.strip()
        self.assertEqual(out, f"http://127.0.0.1:{self.port}|{system_proxy.NO_PROXY}|unset")
        self.server.close()
        out = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=10, env=clean).stdout.strip()
        self.assertEqual(out, "none|none|unset")


if __name__ == "__main__":
    unittest.main()
