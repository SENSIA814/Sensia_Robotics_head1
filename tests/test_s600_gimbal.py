"""Exercise the real protocol against a pseudo-terminal, never a physical device."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from s600_gimbal.calibrate import calibrate
from s600_gimbal.control import Calibration, Controller, PositionNotReached, target_pulse, wait_for_position
from s600_gimbal.port import open_port


class ServoBus:
    def __init__(self):
        self.master, self.slave = os.openpty()
        self.device = os.ttyname(self.slave)
        self.pulses = [1405, 1605]
        self.moves = []
        self.ignore_moves = False
        self.reply_mode = "normal"
        self.stopped = threading.Event()
        self.worker = threading.Thread(target=self.run)
        self.worker.start()

    def run(self):
        buffer = b""
        while not self.stopped.is_set():
            if not select.select([self.master], [], [], 0.05)[0]:
                continue
            buffer += os.read(self.master, 512)
            while b"!" in buffer:
                command, buffer = buffer.split(b"!", 1)
                channel = int(command[1:4])
                if command[4:] == b"PRAD":
                    reply = f"#{channel:03d}P{self.pulses[channel]}!".encode()
                    if self.reply_mode == "fragmented":
                        os.write(self.master, reply[:-2])
                        time.sleep(0.01)
                        os.write(self.master, reply[-2:])
                    else:
                        os.write(self.master, reply)
                        if self.reply_mode == "duplicate":
                            time.sleep(0.01)
                            os.write(self.master, reply)
                else:
                    match = re.fullmatch(rb"#00[01]P(\d{4})T(\d{4})", command)
                    if match:
                        target = int(match[1])
                        self.moves.append((channel, target, int(match[2])))
                        if not self.ignore_moves:
                            self.pulses[channel] = target

    def close(self):
        self.stopped.set()
        self.worker.join()
        os.close(self.master)
        os.close(self.slave)


class GimbalTest(unittest.TestCase):
    def setUp(self):
        self.bus = ServoBus()
        self.addCleanup(self.bus.close)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = Path(directory.name) / "calibration.json"
        self.control = Controller(self.bus.device, self.config)
        self.marks = Calibration(1, (1770, 1605, 1505), (1305, 1405, 1485))

    def test_calibration_capture_and_cancel(self):
        bus = self.bus
        Calibration(self.marks.pan_channel, self.marks.pan, self.marks.tilt, True).save(self.config)
        def record():
            yield "save"  # incomplete measurement must stay in the session
            for name, channel in (("pan", 1), ("tilt", 0)):
                for mark, pulse in zip(("min", "zero", "max"), getattr(self.marks, name)):
                    bus.pulses[channel] = pulse
                    yield f"mark {name} {mark}"
            yield "save"

        with redirect_stdout(StringIO()), patch("builtins.input", side_effect=record()):
            self.assertTrue(calibrate(bus.device, self.config, 1))
        self.assertEqual(bus.moves, [])
        config = Calibration.load(self.config)
        self.assertTrue(config.home_on_start)
        self.assertEqual(config.pan_channel, 1)
        self.assertEqual(tuple(config.pan), self.marks.pan)
        self.assertEqual(tuple(config.tilt), self.marks.tilt)
        original = self.config.read_bytes()
        with redirect_stdout(StringIO()), patch("builtins.input", side_effect=["pan +5", "quit"]):
            self.assertFalse(calibrate(bus.device, self.config, 1))
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(bus.moves, [(1, 1510, 350)])

    def test_fragmented_and_duplicate_replies(self):
        self.bus.reply_mode = "fragmented"
        with open_port(self.bus.device) as port:
            self.assertEqual(port.read(0), 1405)
            self.bus.reply_mode = "duplicate"
            with self.assertRaisesRegex(RuntimeError, "读回失败"):
                port.read(0)

    def test_settling_from_delayed_feedback_without_resending_motion(self):
        port = Mock()
        port.pose.side_effect = [[1464, 1595], [1486, 1595], [1491, 1595]]
        self.assertEqual(wait_for_position(port, [1500, 1600]), [1491, 1595])
        self.assertEqual(port.pose.call_count, 3)
        port.send.assert_not_called()
        port.pose.side_effect = None
        port.pose.return_value = [1464, 1595]
        with self.assertRaises(PositionNotReached) as error:
            wait_for_position(port, [1500, 1600], timeout=0.02)
        self.assertEqual(error.exception.pulses, [1464, 1595])
        port.send.assert_not_called()

    def test_limits_contention_and_failed_feedback(self):
        with self.assertRaisesRegex(ValueError, "尚未标定"):
            self.control.move(0, 0)
        self.marks.save(self.config)
        for value in (float("nan"), float("inf"), -1.01, 1.01):
            with self.assertRaises(ValueError):
                self.control.move(value, 0)
        with open_port(self.bus.device), self.assertRaisesRegex(RuntimeError, "使用中"):
            self.control.move(0, 0)
        self.assertFalse(self.bus.moves)
        self.assertEqual(target_pulse(-1, self.marks.pan), 1770)
        self.assertEqual(target_pulse(1, self.marks.pan), 1505)
        self.bus.ignore_moves = True
        with self.assertRaisesRegex(RuntimeError, "未到位"):
            self.control.move(0.5, -0.5)

    def test_zero_only_config_and_homing(self):
        Calibration(1, (None, 1625, None), (None, 1425, None), True).save(self.config)
        settings = Calibration.load(self.config)
        self.assertFalse(settings.complete)
        self.assertTrue(settings.home_on_start)
        with self.assertRaisesRegex(ValueError, "尚未标定"):
            self.control.move(0.5, 0.5)
        self.assertEqual(self.control.home(), [1425, 1625])
        from s600_gimbal.panel_session import dispatch
        self.bus.pulses = [1405, 1605]
        with open_port(self.bus.device) as port:
            self.assertEqual(dispatch(port, {"operation": "home"}, self.config), [1425, 1625])

    @unittest.skipUnless(os.environ.get("GIMBAL_TEST_ROS") == "1", "requires built ROS overlay")
    def test_ros_and_python(self):
        from s600_gimbal.client import GimbalClient
        # Both the test node and client use a dedicated loopback domain.
        with patch.dict(os.environ, ROS_DOMAIN_ID="183", ROS_AUTOMATIC_DISCOVERY_RANGE="LOCALHOST"):
            node = subprocess.Popen([sys.executable, "-m", "s600_gimbal.cli", "serve",
                                     "--device", self.bus.device, "--config", str(self.config)])
            try:
                with GimbalClient() as client:
                    self.assertEqual(client.state()["pulses_by_id"], [1405, 1605])
                    with self.assertRaisesRegex(RuntimeError, "尚未确认"):
                        client.home()
                    self.assertFalse(self.bus.moves)
                    self.marks.save(self.config)
                    self.assertEqual(client.state()["pan_marks"], list(self.marks.pan))
                    self.assertEqual(client.move(-0.5, 0.5), [1445, 1688])
                    self.assertEqual(client.home(), [1405, 1605])
                    self.assertEqual(self.bus.pulses, [1405, 1605])
            finally:
                node.terminate()
                node.wait(timeout=6)


if __name__ == "__main__":
    unittest.main()
