"""Simulation and explicitly selected SSH transports for the desktop panel."""
import json
import os
from pathlib import Path
import select
import subprocess
import threading
import time

from .control import Calibration, PositionNotReached
from .port import LOW, HIGH
from .diagnostics import bind_request, event, exception_text, request_id, reset_request

SIMULATION_CONFIG = Path(__file__).resolve().parent.parent / "diagnostics/s600_gimbal/simulation_calibration.json"


class Simulator:
    def __init__(self, config=SIMULATION_CONFIG):
        self.config = Path(config)
        self.position = [1500, 1500]
        self.cancelled = threading.Event()

    def state(self):
        calibration = Calibration.load(self.config)
        return dict(pulses=self.position.copy(), calibration=calibration)

    def move(self, channel, target):
        if channel not in (0, 1) or type(target) is not int or not LOW <= target <= HIGH:
            raise ValueError("位置超出协议范围")
        start = self.position[channel]
        duration = max(0.15, abs(target - start) / 500)
        if self.cancelled.wait(duration):
            raise InterruptedError("已取消等待")
        self.position[channel] = target
        return self.position.copy()

    def save(self, calibration):
        calibration.save(self.config)
        return str(self.config)

    def home(self):
        calibration = Calibration.load(self.config)
        if calibration is None:
            raise ValueError("请先保存两轴零位")
        self.move(calibration.pan_channel, round(calibration.pan[1]))
        return self.move(1 - calibration.pan_channel, round(calibration.tilt[1]))

    def close(self):
        pass


class SSHBackend:
    """Persistent, exclusive board calibration session, opened only in SSH mode."""
    def __init__(self, host, user):
        self.host, self.user = host, user
        self.process = None
        self.buffer = b""
        self.cancelled = threading.Event()

    def request(self, payload):
        payload = dict(payload, request_id=request_id())
        token = bind_request(payload["request_id"])
        started = time.monotonic()
        event("ssh_request_start", payload=payload)
        try:
            result = self._request(payload)
            event("ssh_request_done", elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                  result=result)
            return result
        except PositionNotReached as exc:
            event("ssh_position_not_reached", targets=exc.targets, pulses=exc.pulses)
            raise
        except Exception:
            event("ssh_request_error", elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                  traceback=exception_text())
            self.close()
            raise
        finally:
            reset_request(token)

    def _request(self, payload):
        if self.cancelled.is_set():
            raise InterruptedError("已取消等待")
        if self.process is None:
            from .transport import ssh_args
            event("ssh_resolve_start", host=self.host, user=self.user)
            args = ssh_args(self.host, self.user)
            event("ssh_process_start", command=args)
            self.process = subprocess.Popen(
                args +
                ['exec /usr/bin/python3 -u "$HOME/s600_gimbal/panel_session.py"'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                bufsize=0,
            )
            os.set_blocking(self.process.stdout.fileno(), False)
            os.set_blocking(self.process.stderr.fileno(), False)
            event("ssh_process_ready", child_pid=self.process.pid)
        process = self.process
        encoded = json.dumps(payload).encode() + b"\n"
        event("ssh_write_start", bytes=len(encoded))
        if process.stdin.write(encoded) != len(encoded):
            raise OSError("SSH 请求发送不完整，请重新读取位置")
        event("ssh_request_sent")
        timeout = 18 if payload["operation"] in ("move", "home") else 8
        deadline = time.monotonic() + timeout
        errors = bytearray()
        streams = [process.stdout, process.stderr]
        next_wait_log = time.monotonic() + 1
        while b"\n" not in self.buffer:
            if time.monotonic() >= next_wait_log:
                event("ssh_wait", remaining_seconds=round(deadline - time.monotonic(), 2),
                      child_returncode=process.poll())
                next_wait_log = time.monotonic() + 1
            if self.cancelled.is_set():
                raise InterruptedError("已取消等待，已发送的舵机动作可能仍在完成")
            delay = deadline - time.monotonic()
            if delay <= 0:
                raise TimeoutError("SSH 响应超时，请点击读取位置重连")
            ready, _, _ = select.select(streams, [], [], min(delay, 0.1))
            for stream in ready:
                chunk = os.read(stream.fileno(), 8192)
                if stream is process.stderr:
                    if chunk:
                        event("ssh_stderr", text=chunk.decode(errors="replace")[-4096:])
                    errors.extend(chunk)
                    if not chunk:
                        streams.remove(stream)
                elif not chunk:
                    errors.extend(process.stderr.read() or b"")
                    raise RuntimeError(errors.decode(errors="replace") or "SSH 连接已结束")
                else:
                    event("ssh_response_chunk", bytes=len(chunk))
                    self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        reply = json.loads(line)
        event("ssh_response", reply=reply)
        if not reply["success"]:
            if reply.get("error_type") == "position_not_reached":
                raise PositionNotReached(reply["targets"], reply["pulses"])
            raise RuntimeError(reply["message"])
        return reply["result"]

    def state(self):
        result = self.request(dict(operation="state"))
        data = result["calibration"]
        if data:
            result["calibration"] = Calibration(data["pan_channel"], data["pan"], data["tilt"],
                                                data.get("home_on_start", False))
        return result

    def move(self, channel, target):
        return self.request(dict(operation="move", channel=channel, target=target))

    def home(self):
        return self.request(dict(operation="home"))

    def save(self, calibration):
        return self.request(dict(operation="save", pan_channel=calibration.pan_channel,
                                 pan=calibration.pan, tilt=calibration.tilt,
                                 home_on_start=calibration.home_on_start))

    def close(self):
        process, self.process = self.process, None
        self.buffer = b""
        if process:
            event("ssh_close_start", child_pid=process.pid)
            process.stdin.close()
            try:
                process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            process.stdout.close()
            process.stderr.close()
            event("ssh_close_done", returncode=process.returncode)
