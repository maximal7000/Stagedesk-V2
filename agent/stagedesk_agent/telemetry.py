"""A missing source gives None, never an exception."""
import json
import logging
import re
import shutil
from datetime import datetime, timezone

from .power import KIOSK_USER, wayland_command
from .proxy import PROXY

log = logging.getLogger("stagedesk_agent.telemetry")
APT_CACHE_SECONDS = 3600
APT_FAILURE_CACHE_SECONDS = 300
APT_TIMEOUT = 60
MAX_TEXT = 500
_apt_cache = {"at": None, "value": None}


def reset_cache():
    _apt_cache.update(at=None, value=None)


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        log.debug("telemetry source failed: %s", exc)
        return None


def _read(path):
    try:
        return path.read_text(errors="replace")
    except OSError:
        return None


def _output(runner, args, user=None, timeout=10):
    result = runner.run(args, timeout=timeout, user=user)
    return result.out if result.code == 0 else None


def read_cpu_serial(paths):
    match = re.search(r"^Serial\s*:\s*(\S+)", _read(paths.proc / "cpuinfo") or "", re.M)
    return match.group(1) if match else None


def read_model(paths):
    try:
        return (paths.proc / "device-tree" / "model").read_bytes().decode(errors="replace").strip("\x00 \n") or None
    except OSError:
        return None


def _interfaces(runner):
    out = _output(runner, ["ip", "-j", "addr"])
    return json.loads(out) if out else []


def _ipv4(interface):
    for info in interface.get("addr_info", []):
        if info.get("family") == "inet" and info.get("local"):
            return info["local"]
    return None


def _wifi_details(runner, name):
    ssid = signal = None
    out = _safe(_output, runner, ["iw", "dev", name, "link"]) or ""
    match = re.search(r"^\s*SSID:\s*(.+?)\s*$", out, re.M)
    if match:
        ssid = match.group(1)
    match = re.search(r"^\s*signal:\s*(-?\d+)\s*dBm", out, re.M)
    if match:
        signal = int(match.group(1))
    return ssid, signal


def _default_route(runner):
    """The route the Pi reaches the internet through (lowest metric), or None."""
    out = _safe(_output, runner, ["ip", "-j", "route", "show", "default"])
    try:
        routes = [r for r in json.loads(out) if isinstance(r, dict) and r.get("dev")] if out else []
    except ValueError:
        return None
    routes.sort(key=lambda r: r.get("metric") or 0)
    return routes[0] if routes else None


def _nm_connections(runner):
    """{device: NetworkManager connection name}; nmcli -t escapes ':' in names as '\\:'."""
    out = _safe(_output, runner, ["nmcli", "-t", "-f", "DEVICE,CONNECTION", "device"]) or ""
    names = {}
    for line in out.splitlines():
        parts = re.split(r"(?<!\\):", line, maxsplit=1)
        if len(parts) == 2 and parts[1] and parts[1] != "--":
            names[parts[0].replace("\\:", ":")] = parts[1].replace("\\:", ":")
    return names


def _kind(name):
    if name.startswith("wl"):
        return "wifi"
    if name.startswith(("eth", "en", "usb")):
        return "lan"
    return "other"


def _network(runner):
    """The connection to the internet (flat fields, as before) and every interface the Pi has."""
    result = {"kind": None, "ssid": None, "signal_dbm": None, "ip": None, "mac": None, "interfaces": []}
    interfaces = [i for i in _interfaces(runner) if i.get("ifname") and i.get("ifname") != "lo"]
    route = _default_route(runner)
    names = _nm_connections(runner) if interfaces else {}
    entries = []
    for interface in interfaces:
        name = interface["ifname"]
        kind = _kind(name)
        ip = _ipv4(interface)
        entry = {"name": name, "kind": kind, "state": str(interface.get("operstate") or "").lower() or None,
                 "ip": ip, "prefix": None, "mac": interface.get("address"), "ssid": None, "signal_dbm": None,
                 "connection": names.get(name), "gateway": None, "default": bool(route and route.get("dev") == name)}
        for info in interface.get("addr_info", []):
            if info.get("family") == "inet" and info.get("local") == ip:
                entry["prefix"] = info.get("prefixlen")
        if entry["default"]:
            entry["gateway"] = route.get("gateway")
        if kind == "wifi" and ip:
            entry["ssid"], entry["signal_dbm"] = _wifi_details(runner, name)
        entries.append(entry)
    result["interfaces"] = entries
    # The internet connection wins (a SICP cable to the screen has an address but no route); without a route
    # a cable wins over wifi, as before.
    candidates = [e for e in entries if e["ip"]]
    candidates.sort(key=lambda e: (not e["default"], e["kind"] == "wifi"))
    if candidates:
        chosen = candidates[0]
        result.update(kind="wifi" if chosen["kind"] == "wifi" else "lan", ip=chosen["ip"], mac=chosen["mac"],
                      ssid=chosen["ssid"], signal_dbm=chosen["signal_dbm"])
    return result


def _temperature(runner):
    match = re.search(r"temp=(-?[\d.]+)", _output(runner, ["vcgencmd", "measure_temp"]) or "")
    return float(match.group(1)) if match else None


def _throttled(runner):
    """(now, since_boot): under-voltage, frequency cap, throttled or soft temperature limit."""
    match = re.search(r"throttled=(0x[0-9a-fA-F]+)", _output(runner, ["vcgencmd", "get_throttled"]) or "")
    if not match:
        return None, None
    value = int(match.group(1), 16)
    return bool(value & 0xF), bool(value & 0xF0000)


def _disk_percent(paths):
    usage = shutil.disk_usage(paths.root)
    return round(usage.used / usage.total * 100, 1)


def _ram_percent(paths):
    text = _read(paths.proc / "meminfo")
    total = int(re.search(r"^MemTotal:\s+(\d+)", text, re.M).group(1))
    available = int(re.search(r"^MemAvailable:\s+(\d+)", text, re.M).group(1))
    return round((total - available) / total * 100, 1)


def _uptime(paths):
    return int(float(_read(paths.proc / "uptime").split()[0]))


def _os_name(paths):
    match = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', _read(paths.root / "etc" / "os-release") or "", re.M)
    return match.group(1) if match else None


def _agent_version(paths):
    return (_read(paths.opt_dir / "VERSION") or "").strip() or None


def _system(runner, paths):
    now_flag, since_flag = _safe(_throttled, runner) or (None, None)
    return {
        "temperature_c": _safe(_temperature, runner),
        "throttled_now": now_flag,
        "throttled_since_boot": since_flag,
        "disk_percent": _safe(_disk_percent, paths),
        "ram_percent": _safe(_ram_percent, paths),
        "uptime_s": _safe(_uptime, paths),
        "model": _safe(read_model, paths),
        "serial": _safe(read_cpu_serial, paths),
        "os": _safe(_os_name, paths),
        "agent_version": _safe(_agent_version, paths),
    }


MAX_MODES = 60
_MODE_LINE = re.compile(r"^\s+(\d+x\d+) px, ([\d.]+) Hz(.*)$", re.M)


def _refresh(value):
    return value.rstrip("0").rstrip(".") if "." in value else value


def _screen_output(runner, paths):
    """First output of wlr-randr: name, current resolution, offered modes (WxH@Hz) and rotation."""
    out = _output(runner, wayland_command(["wlr-randr"], paths.root), user=KIOSK_USER)
    if not out:
        return {}
    first = re.search(r"^(\S+)", out, re.M)
    modes, resolution = [], None
    for size, refresh, flags in _MODE_LINE.findall(out):
        mode = f"{size}@{_refresh(refresh)}"
        if mode not in modes and len(modes) < MAX_MODES:
            modes.append(mode)
        if "current" in flags:
            resolution = size
    transform = re.search(r"^\s+Transform: (\S+)", out, re.M)
    return {"output": first.group(1) if first else None, "resolution": resolution, "modes": modes,
            "transform": transform.group(1) if transform else None}


def _browser_running(runner):
    result = runner.run(["systemctl", "is-active", "stagedesk-kiosk"], timeout=10)
    if result.code == 127 or result.code == 124:
        return None
    return result.out.strip() == "active"


def _display(runner, paths, power_status):
    screen_output = _safe(_screen_output, runner, paths) or {}
    return {
        "resolution": screen_output.get("resolution"),
        "output": screen_output.get("output"),
        "modes": screen_output.get("modes", []),
        "transform": screen_output.get("transform"),
        "browser_running": _safe(_browser_running, runner),
        "power": power_status,
    }


def _state(paths):
    data = json.loads(_read(paths.state_dir / "update-state.json"))
    return data if isinstance(data, dict) else {}


def _pending_from_apt(runner, now):
    cached_at = _apt_cache["at"]
    if cached_at is not None:
        ttl = APT_CACHE_SECONDS if _apt_cache["value"] is not None else APT_FAILURE_CACHE_SECONDS
        if (now - cached_at).total_seconds() < ttl:
            return _apt_cache["value"]
    out = _output(runner, ["apt-get", "-s", "upgrade"], timeout=APT_TIMEOUT)
    value = None if out is None else sum(1 for line in out.splitlines() if line.startswith("Inst "))
    _apt_cache.update(at=now, value=value)
    return value


def _reboot_since(paths):
    stamp = (paths.root / "var" / "run" / "reboot-required").stat().st_mtime
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def _updates(runner, paths, now):
    state = _safe(_state, paths) or {}
    pending = state.get("pending_packages")
    if not isinstance(pending, int) or isinstance(pending, bool):
        pending = _safe(_pending_from_apt, runner, now)
    error = state.get("last_error")
    return {
        "last_at": state.get("last_at") if isinstance(state.get("last_at"), str) else None,
        "last_ok": state.get("last_ok") if isinstance(state.get("last_ok"), bool) else None,
        "last_error": str(error)[:MAX_TEXT] if error else None,
        "pending_packages": pending,
        "reboot_required_since": _safe(_reboot_since, paths),
    }


def collect(runner, paths, now, power_status=None):
    """`power_status` is the last known status text of the power module."""
    return {
        "network": _safe(_network, runner) or {"kind": None, "ssid": None, "signal_dbm": None, "ip": None, "mac": None,
                                            "interfaces": []},
        "system": _system(runner, paths),
        "display": _display(runner, paths, power_status),
        "updates": _updates(runner, paths, now),
        "proxy": PROXY.status(),
    }
