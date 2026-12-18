"""HTTP proxy for networks that only allow web access through one (e.g. the school WLAN).

The proxy is only used while it answers: in a network without it (the old WLAN, a fallback, a test bench)
the Pi goes out directly. That makes it safe to set the proxy before switching networks.
"""
import logging
import re
import socket
import threading
import time
import urllib.request

log = logging.getLogger("stagedesk_agent.proxy")
CHECK_INTERVAL = 60
CONNECT_TIMEOUT = 2
_URL = re.compile(r"^http://([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?):(\d{1,5})/?$")


def parse(url):
    """Return (host, port) for http://host:port[/], else None."""
    match = _URL.match(url.strip()) if isinstance(url, str) else None
    if not match:
        return None
    port = int(match.group(2))
    return (match.group(1), port) if 0 < port < 65536 else None


def normalize(url):
    """'' for no proxy, http://host:port for a valid one, None for anything else."""
    if url is None or (isinstance(url, str) and not url.strip()):
        return ""
    parsed = parse(url)
    return f"http://{parsed[0]}:{parsed[1]}" if parsed else None


def _reachable(host, port):
    try:
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT):
            return True
    except OSError:
        return False


class Proxy:
    def __init__(self, probe=_reachable, clock=time.monotonic, interval=CHECK_INTERVAL):
        self.probe, self.clock, self.interval = probe, clock, interval
        self._lock = threading.Lock()
        self.url = ""
        self._checked_at = None
        self._reachable = False

    def configure(self, url):
        """A malformed value counts as no proxy (the server validates; an old config may not be)."""
        clean = normalize(url)
        if clean is None:
            log.warning("proxy %r ignored: expected http://host:port", url)
            clean = ""
        with self._lock:
            if clean != self.url:
                self.url, self._checked_at, self._reachable = clean, None, False
                log.info("proxy set to %s", clean or "none")

    def active(self):
        """The proxy URL while it answers, else None. Checks at most once per interval."""
        with self._lock:
            url = self.url
            if not url:
                return None
            now = self.clock()
            if self._checked_at is not None and now - self._checked_at < self.interval:
                return url if self._reachable else None
        host, port = parse(url)
        reachable = self.probe(host, port)
        with self._lock:
            if url == self.url:
                if reachable != self._reachable or self._checked_at is None:
                    log.info("proxy %s %s", url, "reachable" if reachable else "not reachable, going direct")
                self._checked_at, self._reachable = self.clock(), reachable
        return url if reachable else None

    def status(self):
        active = self.active()
        return {"configured": self.url or None, "active": active is not None}

    def urlopen(self, request, timeout):
        """urllib.request.urlopen through the proxy while it answers; never through environment proxies."""
        url = self.active()
        handler = urllib.request.ProxyHandler({"http": url, "https": url} if url else {})
        return urllib.request.build_opener(handler).open(request, timeout=timeout)

    def websocket_options(self):
        url = self.active()
        if not url:
            return {}
        host, port = parse(url)
        return {"http_proxy_host": host, "http_proxy_port": port, "proxy_type": "http"}

    def apt_options(self):
        url = self.active()
        if not url:
            return []
        return ["-o", f"Acquire::http::Proxy={url}", "-o", f"Acquire::https::Proxy={url}"]

    def pac(self):
        """For Chromium: proxy first, direct when it does not answer; local addresses always direct."""
        if not self.url:
            return 'function FindProxyForURL(url, host) { return "DIRECT"; }\n'
        host, port = parse(self.url)
        return ("function FindProxyForURL(url, host) {\n"
                '  if (isPlainHostName(host) || host == "localhost" || shExpMatch(host, "127.*")) return "DIRECT";\n'
                f'  return "PROXY {host}:{port}; DIRECT";\n'
                "}\n")


PROXY = Proxy()
