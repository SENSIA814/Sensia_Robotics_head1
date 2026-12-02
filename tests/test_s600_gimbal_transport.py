"""Exercise SSH failure recovery using local subprocesses."""
import subprocess
import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

from s600_gimbal.panel_backend import SSHBackend
from s600_gimbal.control import PositionNotReached
from s600_gimbal.transport import connection_defaults, ssh_args


class TransportTest(unittest.TestCase):
    def test_destination_validation_and_dedicated_socket(self):
        with patch.dict(os.environ, S600_SSH_CONTROL_PATH="/tmp/test-gimbal-%C"):
            arguments = ssh_args("s600.example", "robot")
        self.assertEqual(arguments[-1], "robot@s600.example")
        self.assertEqual(arguments[arguments.index("-S") + 1], "/tmp/test-gimbal-%C")
        self.assertIn("BatchMode=yes", arguments)
        self.assertIn("StrictHostKeyChecking=yes", arguments)
        for host, user in (("-oProxyCommand=bad", "robot"), ("s600;bad", "robot"),
                           ("s600", "robot@other"), ("s600", "robot;bad")):
            with self.assertRaises(ValueError):
                ssh_args(host, user)

    def test_connection_environment(self):
        with patch.dict(os.environ, S600_HOST="s600.example", S600_USER="tester"):
            self.assertEqual(connection_defaults(), ("s600.example", "tester"))

    def test_not_reached_keeps_session_for_next_query(self):
        script = """import json,sys
for line in sys.stdin:
 request=json.loads(line)
 if request['operation']=='home':
  response=dict(success=False,error_type='position_not_reached',targets=[1500,1600],pulses=[1464,1595])
 else:
  response=dict(success=True,result=dict(pulses=[1491,1595],calibration=None))
 print(json.dumps(response),flush=True)
"""
        popen = subprocess.Popen
        def start(*args, **kwargs):
            return popen([sys.executable, "-u", "-c", script], **kwargs)
        backend = SSHBackend("test", "test")
        with patch("s600_gimbal.transport.ssh_args", return_value=[]), patch(
            "s600_gimbal.panel_backend.subprocess.Popen", side_effect=start
        ) as launch:
            try:
                with self.assertRaises(PositionNotReached) as error:
                    backend.home()
                self.assertEqual(error.exception.pulses, [1464, 1595])
                self.assertIsNotNone(backend.process)
                self.assertEqual(backend.state()["pulses"], [1491, 1595])
                self.assertEqual(launch.call_count, 1)
            finally:
                backend.close()

    def test_failed_request_closes_connection_and_next_read_reconnects(self):
        scripts = iter([
            "import sys; sys.stdin.readline(); print('{\"success\":false,\"message\":\"device unavailable\"}',flush=True)",
            "import sys; sys.stdin.readline(); print('{\"success\":true,\"result\":{\"pulses\":[1500,1600],\"calibration\":null}}',flush=True)",
        ])
        popen = subprocess.Popen
        def start(*args, **kwargs):
            return popen([sys.executable, "-u", "-c", next(scripts)], **kwargs)
        backend = SSHBackend("test", "test")
        with patch("s600_gimbal.transport.ssh_args", return_value=[]), patch(
            "s600_gimbal.panel_backend.subprocess.Popen", side_effect=start
        ) as launch:
            with self.assertRaisesRegex(RuntimeError, "device unavailable"):
                backend.move(0, 1200)
            self.assertIsNone(backend.process)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(backend.state()["pulses"], [1500, 1600])
            self.assertEqual(launch.call_count, 2)
            backend.close()

    def test_stalled_response_can_be_cancelled_after_stderr_eof(self):
        popen = subprocess.Popen
        def start(*args, **kwargs):
            return popen([sys.executable, "-u", "-c",
                          "import os,sys,time; os.close(2); sys.stdin.readline(); time.sleep(30)"], **kwargs)
        backend = SSHBackend("test", "test")
        timer = threading.Timer(0.2, backend.cancelled.set)
        with patch("s600_gimbal.transport.ssh_args", return_value=[]), patch(
            "s600_gimbal.panel_backend.subprocess.Popen", side_effect=start
        ):
            timer.start()
            started = time.monotonic()
            try:
                with self.assertRaises(InterruptedError):
                    backend.home()
                self.assertLess(time.monotonic() - started, 1.5)
                self.assertIsNone(backend.process)
            finally:
                timer.cancel()
                backend.close()
