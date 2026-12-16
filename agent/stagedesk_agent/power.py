"""Logic ported from scripts/stagedesk-power*.py. Status texts: "an", "standby", "aus", "Fehler: <Text>"."""
import glob
import logging
import os
import re
import select
import socket
import termios
import threading
import time
from functools import reduce

from .cec_session import CecNoAnswer, CecUnavailable

log = logging.getLogger("stagedesk_agent.power")
KIOSK_USER = "pi"
RUNTIME_DIR = "/run/user/1000"
CEC_CLIENT = ["cec-client", "-s", "-d", "1"]
SICP_ATTEMPTS = 7
CEC_QUERY_ATTEMPTS = 2
CEC_QUERY_PAUSE = 1
# A TV that stays silent this long shows as an error; shorter gaps keep the last known state.
CEC_SILENCE_LIMIT = 120
SERIAL_BY_ID = "/dev/serial/by-id"
SERIAL_ATTEMPTS = 3
SERIAL_TIMEOUT = 1.5
SICP_ACK, SICP_NAK, SICP_NAV = 0x06, 0x15, 0x18


class PowerError(Exception):
    pass


def wayland_command(args, root="/"):
    sockets = sorted(os.path.basename(p) for p in glob.glob(os.path.join(root, RUNTIME_DIR.lstrip("/"), "wayland-*"))
                     if not p.endswith(".lock"))
    display = sockets[0] if sockets else "wayland-0"
    return ["env", f"XDG_RUNTIME_DIR={RUNTIME_DIR}", f"WAYLAND_DISPLAY={display}"] + list(args)


def _text(value, default):
    return str(value) if value not in (None, "") else default


class PowerController:
    """`set` and `status` never raise; they return a status text."""

    def __init__(self, config, runner, sleep=time.sleep):
        self.config = config if isinstance(config, dict) else {}
        self.runner = runner
        self.sleep = sleep

    def set(self, on):
        try:
            return self._set(bool(on))
        except Exception as exc:
            log.warning("power: %s", exc)
            return f"Fehler: {exc}"

    def status(self):
        try:
            return self._status()
        except Exception as exc:
            log.warning("power status: %s", exc)
            return f"Fehler: {exc}"

    def confirmed_status(self):
        """The state as the display reports it right now, or None when it cannot tell. Switching skips
        the command only on a confirmed state."""
        status = self.status()
        return None if str(status).startswith("Fehler") else status

    def stop(self):
        pass

    def _set(self, on):
        raise NotImplementedError

    def _status(self):
        raise NotImplementedError

    def _check(self, result, what):
        if result.code != 0:
            raise PowerError((result.err or result.out).strip() or f"{what} endete mit Code {result.code}")
        return result


class CecPower(PowerController):
    """With a CecSession the open cec-client carries commands and status reads. Without one (or when it
    fails) each command starts its own cec-client, which announces the Pi to the TV again and makes many
    TVs show a message; so that path reads the state only while it is unknown."""

    def __init__(self, config, runner, cec_session=None, clock=time.monotonic, **kw):
        super().__init__(config, runner, **kw)
        self.device = _text(self.config.get("cec_device"), "0")
        self.session = cec_session
        self.clock = clock
        self._known = None
        self._silent_since = None

    def command(self, command):
        if self.session is not None:
            try:
                self.session.send(command)
                return
            except CecUnavailable as exc:
                log.warning("cec session: %s, single command instead", exc)
        self._cec(command)

    def _cec(self, command):
        result = self.runner.run(CEC_CLIENT, timeout=20, input=f"{command}\n")
        # Like the legacy scripts: cec-client often exits non-zero although it worked.
        # Only a missing binary or a timeout is a failure.
        if result.code in (124, 127):
            raise PowerError((result.err or result.out).strip() or f"cec-client endete mit Code {result.code}")
        return result

    def _set(self, on):
        command = f"on {self.device}" if on else f"standby {self.device}"
        self.command(command)
        log.info("CEC: %s gesendet", command)
        self._known = "an" if on else "standby"
        return self._known

    def _query(self):
        """The TV's answer over the session, or None when it stays silent; raises CecUnavailable when the
        session cannot run."""
        for attempt in range(CEC_QUERY_ATTEMPTS):
            try:
                state = self.session.query_power(self.device)
            except CecNoAnswer:
                if attempt < CEC_QUERY_ATTEMPTS - 1:
                    self.sleep(CEC_QUERY_PAUSE)
                continue
            self._known, self._silent_since = state, None
            return state
        if self._silent_since is None:
            self._silent_since = self.clock()
        return None

    def confirmed_status(self):
        """Never confirmed, so switching always sends the command: some TVs (LG signage) answer "on" in
        standby, and skipping on that left the screen dark. A TV already in the wanted state ignores the
        command, and commands only go out when the wanted state changes."""
        return None

    def _status(self):
        if self.session is not None:
            try:
                state = self._query()
            except CecUnavailable as exc:
                log.warning("cec session: %s", exc)
            else:
                # A running session never falls back to single cec-clients: those announce the Pi again.
                if state is not None:
                    return state
                if self.clock() - self._silent_since >= CEC_SILENCE_LIMIT:
                    raise PowerError("Fernseher antwortet nicht über CEC")
                return self._known or self.session.state or "unbekannt"
        if self._known is not None:
            return self._known
        out = self._cec(f"pow {self.device}").out
        if "power status: on" in out:
            self._known = "an"
        elif "power status: standby" in out:
            self._known = "standby"
        else:
            raise PowerError("CEC-Status nicht lesbar")
        return self._known


class HdmiPower(PowerController):
    def __init__(self, config, runner, watchdog_interval=3, **kw):
        super().__init__(config, runner, **kw)
        self.output = _text(self.config.get("output"), "HDMI-A-1")
        self._want_off = False
        self._interval = watchdog_interval
        self._stop = threading.Event()
        self._lock = threading.Lock()
        threading.Thread(target=self._watchdog, daemon=True, name="hdmi-watchdog").start()

    def _wlr(self, flag):
        args = wayland_command(["wlr-randr", "--output", self.output, flag])
        return self._check(self.runner.run(args, timeout=10, user=KIOSK_USER), "wlr-randr")

    def _watchdog(self):
        # cage turns a switched-off output back on after a while; keep asserting --off while off is wanted.
        while not self._stop.wait(self._interval):
            with self._lock:
                if self._want_off and not self._stop.is_set():
                    try:
                        self._wlr("--off")
                    except Exception as exc:
                        log.warning("hdmi watchdog: %s", exc)

    def _set(self, on):
        with self._lock:
            self._want_off = not on
            self._wlr("--on" if on else "--off")
        return "an" if on else "aus"

    def _status(self):
        return "aus" if self._want_off else "an"  # the wanted state; the hardware flaps

    def stop(self):
        self._stop.set()


class HybridPower(PowerController):
    """CEC standby does not work on this panel, so off goes via SICP over TCP."""

    def __init__(self, config, runner, connect=socket.create_connection, cec_session=None, **kw):
        super().__init__(config, runner, **kw)
        self.connect = connect
        self.ip = self.config.get("display_ip")
        self.port = int(_text(self.config.get("display_port"), "5000"))
        self.monitor_id = int(_text(self.config.get("monitor_id"), "0"))
        self.cec = CecPower(self.config, runner, cec_session=cec_session, **kw)

    def _frame(self, data):
        packet = [0xA6, self.monitor_id, 0, 0, 0, len(data) + 2, 0x01] + list(data)
        packet.append(reduce(lambda a, b: a ^ b, packet, 0))
        return bytes(packet)

    def _sicp(self, data, timeout=2):
        try:
            sock = self.connect((self.ip, self.port), timeout=timeout)
            try:
                sock.sendall(self._frame(data))
                try:
                    return sock.recv(64)
                except socket.timeout:
                    return b""
            finally:
                sock.close()
        except OSError:
            return None

    def _need_ip(self):
        if not self.ip:
            raise PowerError("display_ip fehlt in der Power-Konfiguration")

    def _set(self, on):
        self._need_ip()
        if on:
            for _ in range(2):
                self.cec.command(f"on {self.cec.device}")
                self.sleep(1)
                self.cec.command("as")
                self.sleep(1)
            return "an"
        for attempt in range(SICP_ATTEMPTS):
            if self._sicp([0x18, 0x01]) is not None:
                return "standby"
            if attempt < SICP_ATTEMPTS - 1:
                self.sleep(1)
        raise PowerError(f"Display {self.ip}:{self.port} per SICP nicht erreichbar")

    def _status(self):
        self._need_ip()
        reply = self._sicp([0x19])
        if reply is None:
            return "standby"  # the NIC is off in standby
        i = reply.find(b"\x19")
        if 0 <= i < len(reply) - 1 and reply[i + 1] == 1:
            return "standby"
        return "an"


def sicp_serial_frame(monitor_id, data):
    """SICP as older Philips displays (BDL3215E) speak it over RS232: size, monitor ID, data, XOR checksum;
    no group byte (with one they answer NAK)."""
    packet = [len(data) + 3, monitor_id] + list(data)
    packet.append(reduce(lambda a, b: a ^ b, packet, 0))
    return bytes(packet)


def sicp_serial_reply(reply):
    """The data bytes of the first complete, valid reply, or None."""
    if len(reply) < 4 or reply[0] < 4 or len(reply) < reply[0]:
        return None
    packet = reply[:reply[0]]
    if reduce(lambda a, b: a ^ b, packet[:-1], 0) != packet[-1]:
        return None
    return packet[2:-1]


class SerialPort:
    """Serial port at 9600 8N1, raw; termios only, so the agent needs no extra package (pyserial)."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(self.fd)
            attrs[0] = attrs[1] = attrs[3] = 0
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            attrs[4] = attrs[5] = termios.B9600
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        except Exception:
            os.close(self.fd)
            raise

    def exchange(self, packet, timeout):
        termios.tcflush(self.fd, termios.TCIOFLUSH)
        os.write(self.fd, packet)
        reply, end = b"", time.monotonic() + timeout
        while time.monotonic() < end:
            if select.select([self.fd], [], [], 0.05)[0]:
                reply += os.read(self.fd, 64)
                if reply and len(reply) >= reply[0] >= 4:
                    break
        return reply

    def close(self):
        os.close(self.fd)


# Status and switching from the agent and the power check never talk over the same port at once
_SERIAL_LOCK = threading.Lock()


class SerialPower(PowerController):
    """Philips SICP over RS232 (USB serial adapter). Switches on and off and reads the real state."""

    def __init__(self, config, runner, open_port=SerialPort, by_id_dir=SERIAL_BY_ID, **kw):
        super().__init__(config, runner, **kw)
        self.open_port = open_port
        self.by_id_dir = by_id_dir
        self.monitor_id = int(_text(self.config.get("monitor_id"), "1"))

    def port(self):
        configured = _text(self.config.get("serial_port"), "")
        if configured:
            return configured
        found = sorted(glob.glob(os.path.join(self.by_id_dir, "*")))
        if not found:
            raise PowerError("Kein serieller Adapter gefunden")
        return found[0]

    def ask(self, data, timeout=SERIAL_TIMEOUT):
        """The data bytes of the reply, or None without a valid answer."""
        path = self.port()
        with _SERIAL_LOCK:
            port = self.open_port(path)
            try:
                return sicp_serial_reply(port.exchange(sicp_serial_frame(self.monitor_id, data), timeout))
            finally:
                port.close()

    def _set(self, on):
        problem = f"Bildschirm antwortet nicht über RS232 ({self.port()})"
        for attempt in range(SERIAL_ATTEMPTS):
            data = self.ask([0x18, 0x02 if on else 0x01])
            if data and data[-1] == SICP_ACK:
                return "an" if on else "standby"
            if data and data[-1] == SICP_NAK:
                problem = "Bildschirm lehnt den Befehl ab (NAK)"
            elif data and data[-1] == SICP_NAV:
                problem = "Bildschirm kennt den Befehl nicht (NAV)"
            if attempt < SERIAL_ATTEMPTS - 1:
                self.sleep(1)
        raise PowerError(problem)

    def _status(self):
        data = self.ask([0x19])
        if data is None:
            raise PowerError(f"Bildschirm antwortet nicht über RS232 ({self.port()})")
        if len(data) >= 2 and data[0] == 0x19:
            # 02 = on; the BDL3215E reports 03 after "off", other models 01
            return "an" if data[1] == 0x02 else "standby"
        raise PowerError(f"unerwartete Antwort {bytes(data).hex(' ')}")


class DdcPower(PowerController):
    def __init__(self, config, runner, **kw):
        super().__init__(config, runner, **kw)
        self.vcp_on = _text(self.config.get("vcp_on"), "01")
        self.vcp_off = _text(self.config.get("vcp_off"), "04")
        # Some displays switch but answer the read-back wrongly (or not at all while in standby).
        self.verify_flag = ["--noverify"] if self.config.get("no_verify") is True else []
        self._on = True

    def _set(self, on):
        value = self.vcp_on if on else self.vcp_off
        result = None
        for attempt in range(2):  # DDC is slow and sometimes flaky
            result = self.runner.run(["ddcutil", "setvcp", "D6", value, *self.verify_flag], timeout=15)
            if result.code == 0:
                self._on = on
                return "an" if on else "aus"
            if attempt == 0:
                self.sleep(1)
        self._check(result, "ddcutil")

    def _status(self):
        return "an" if self._on else "aus"


class NonePower(PowerController):
    def _set(self, on):
        return "keine Steuerung"

    def _status(self):
        return "keine Steuerung"


METHODS = {"cec": CecPower, "hdmi": HdmiPower, "hybrid": HybridPower, "serial": SerialPower, "ddc": DdcPower,
           "none": NonePower}


def make_power(method, config, runner, **options):
    try:
        cls = METHODS[method]
    except KeyError:
        raise ValueError(f"unbekannte Power-Methode: {method}") from None
    accepted = {"sleep"}
    if cls is HdmiPower:
        accepted.add("watchdog_interval")
    if cls is HybridPower:
        accepted.add("connect")
    if cls is SerialPower:
        accepted.update({"open_port", "by_id_dir"})
    if cls in (CecPower, HybridPower):
        accepted.add("cec_session")
    return cls(config, runner, **{k: v for k, v in options.items() if k in accepted})
