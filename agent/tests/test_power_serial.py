import tempfile
import unittest
from pathlib import Path

from stagedesk_agent.power import make_power, sicp_serial_frame
from stagedesk_agent.power_probe import probe, recommend
from tests.fakes import FakeRunner

# Real replies of a Philips BDL3215E (SICP without group byte, monitor ID 1)
REPLY_ON = bytes.fromhex("05 01 19 02 1f")
REPLY_STANDBY = bytes.fromhex("05 01 19 03 1e")
REPLY_ACK = bytes.fromhex("05 01 00 06 02")
REPLY_NAK = bytes.fromhex("05 01 00 15 11")
REPLY_MODEL = bytes.fromhex("19 01 a2 4d 4f 44 45 4c 20 4e 41 4d 45 20 3a 20 42 44 4c 33 32 31 35 45 e2")


def no_sleep(_seconds):
    pass


class FakePort:
    """Answers each packet with the next reply; records what was sent and which port was opened."""

    def __init__(self, replies, fail_open=False):
        self.replies = list(replies)
        self.sent = []
        self.opened = []
        self.closed = 0
        self.fail_open = fail_open

    def open(self, path):
        if self.fail_open:
            raise OSError(2, "No such file or directory", path)
        self.opened.append(path)
        return self

    def exchange(self, packet, timeout):
        self.sent.append(bytes(packet))
        return self.replies.pop(0) if self.replies else b""

    def close(self):
        self.closed += 1


def serial(config, port, by_id=None):
    return make_power("serial", config, FakeRunner(), open_port=port.open, by_id_dir=by_id or "/nonexistent",
                      sleep=no_sleep)


class FrameTests(unittest.TestCase):
    def test_frames_match_the_bytes_the_display_understood(self):
        self.assertEqual(sicp_serial_frame(1, [0x19]), bytes.fromhex("04 01 19 1c"))
        self.assertEqual(sicp_serial_frame(1, [0x18, 0x01]), bytes.fromhex("05 01 18 01 1d"))
        self.assertEqual(sicp_serial_frame(1, [0x18, 0x02]), bytes.fromhex("05 01 18 02 1e"))
        self.assertEqual(sicp_serial_frame(1, [0xA2, 0x01]), bytes.fromhex("05 01 a2 01 a7"))


class SerialPowerTests(unittest.TestCase):
    CONFIG = {"serial_port": "/dev/ttyUSB0", "monitor_id": 1}

    def test_status_reads_on_and_standby(self):
        self.assertEqual(serial(self.CONFIG, FakePort([REPLY_ON])).status(), "an")
        # The BDL3215E reports 03 after "off"; 01 counts as standby as well
        self.assertEqual(serial(self.CONFIG, FakePort([REPLY_STANDBY])).status(), "standby")
        self.assertEqual(serial(self.CONFIG, FakePort([bytes.fromhex("05 01 19 01 1c")])).status(), "standby")

    def test_status_without_answer_is_an_error_and_not_confirmed(self):
        power = serial(self.CONFIG, FakePort([b"", b""]))
        self.assertEqual(power.status(), "Fehler: Bildschirm antwortet nicht über RS232 (/dev/ttyUSB0)")
        self.assertIsNone(power.confirmed_status())

    def test_status_rejects_a_broken_checksum(self):
        self.assertTrue(serial(self.CONFIG, FakePort([bytes.fromhex("05 01 19 02 00")])).status().startswith("Fehler"))

    def test_off_and_on_send_the_power_command_and_wait_for_ack(self):
        port = FakePort([REPLY_ACK, REPLY_ACK])
        power = serial(self.CONFIG, port)
        self.assertEqual(power.set(False), "standby")
        self.assertEqual(power.set(True), "an")
        self.assertEqual(port.sent, [bytes.fromhex("05 01 18 01 1d"), bytes.fromhex("05 01 18 02 1e")])
        self.assertEqual(port.opened, ["/dev/ttyUSB0", "/dev/ttyUSB0"])
        self.assertEqual(port.closed, 2)

    def test_switch_retries_and_then_reports_the_refusal(self):
        port = FakePort([b"", REPLY_NAK, REPLY_NAK])
        result = serial(self.CONFIG, port).set(False)
        self.assertEqual(len(port.sent), 3)
        self.assertEqual(result, "Fehler: Bildschirm lehnt den Befehl ab (NAK)")

    def test_switch_succeeds_on_a_later_attempt(self):
        self.assertEqual(serial(self.CONFIG, FakePort([b"", REPLY_ACK])).set(True), "an")

    def test_monitor_id_from_config(self):
        port = FakePort([b""])
        serial({"serial_port": "/dev/ttyUSB0", "monitor_id": 3}, port).status()
        self.assertEqual(port.sent[0], sicp_serial_frame(3, [0x19]))

    def test_empty_port_takes_the_first_adapter_by_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("usb-Keyspan_USA-19H-if00-port0", "usb-Other-if00-port0"):
                (Path(tmp) / name).touch()
            port = FakePort([REPLY_ON])
            self.assertEqual(serial({"serial_port": ""}, port, by_id=tmp).status(), "an")
            self.assertEqual(port.opened, [str(Path(tmp) / "usb-Keyspan_USA-19H-if00-port0")])
            # Default monitor ID 1
            self.assertEqual(port.sent[0], bytes.fromhex("04 01 19 1c"))

    def test_no_adapter_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(serial({}, FakePort([]), by_id=tmp).status(), "Fehler: Kein serieller Adapter gefunden")

    def test_port_that_cannot_be_opened_is_an_error(self):
        self.assertTrue(serial(self.CONFIG, FakePort([], fail_open=True)).set(True).startswith("Fehler: "))


class SerialProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.by_id = self.root / "dev/serial/by-id"

    def tearDown(self):
        self.tmp.cleanup()

    def row(self, port, config=None):
        # No other methods matter here: an empty runner makes them fail
        result = probe(FakeRunner({}), config or {}, root=str(self.root), open_port=port.open)
        return next(r for r in result["methods"] if r["method"] == "serial"), result

    def test_no_adapter_is_skipped(self):
        row, _ = self.row(FakePort([]))
        self.assertEqual(row["state"], "skip")

    def test_answering_display_names_model_and_state(self):
        self.by_id.mkdir(parents=True)
        (self.by_id / "usb-Keyspan_USA-19H-if00-port0").touch()
        row, result = self.row(FakePort([REPLY_ON, REPLY_MODEL]))
        self.assertEqual(row["state"], "ok")
        self.assertEqual(row["text"], "Display antwortet über usb-Keyspan_USA-19H-if00-port0: BDL3215E, Status lesbar: an.")
        self.assertEqual(result["recommended"], "serial")

    def test_silent_display_fails_with_hints(self):
        self.by_id.mkdir(parents=True)
        (self.by_id / "usb-Keyspan_USA-19H-if00-port0").touch()
        row, _ = self.row(FakePort([b""]))
        self.assertEqual(row["state"], "fail")
        self.assertIn("RS232 IN", row["text"])

    def test_configured_port_is_used(self):
        port = FakePort([REPLY_ON, b""])
        row, _ = self.row(port, {"serial_port": "/dev/ttyUSB1", "monitor_id": 2})
        self.assertEqual(port.opened[0], "/dev/ttyUSB1")
        self.assertEqual(port.sent[0], sicp_serial_frame(2, [0x19]))
        self.assertEqual(row["state"], "ok")

    def test_serial_is_recommended_before_cec(self):
        rows = [{"method": "cec", "state": "ok"}, {"method": "serial", "state": "ok"}]
        self.assertEqual(recommend(rows), "serial")
        self.assertEqual(recommend([{"method": "cec", "state": "ok"}, {"method": "serial", "state": "fail"}]), "cec")


if __name__ == "__main__":
    unittest.main()
