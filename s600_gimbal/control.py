"""Position limits, calibrated two-axis moves, and measured feedback."""
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import tempfile
import time

from .port import DEFAULT_DEVICE, HIGH, LOW, TOLERANCE, open_port
from .diagnostics import event

DEFAULT_CONFIG = Path.home() / ".config/s600_gimbal/calibration.json"


class PositionNotReached(RuntimeError):
    def __init__(self, targets, pulses):
        self.targets, self.pulses = targets, pulses
        super().__init__(f"未到位，目标 {targets}，实测 {pulses}")


def wait_for_position(port, targets, timeout=2.0):
    """Allow settling after the commanded duration, without sending another move."""
    started = time.monotonic()
    consecutive = 0
    while True:
        measured = port.pose()
        reached = all(target is None or abs(actual - target) <= TOLERANCE
                      for actual, target in zip(measured, targets))
        consecutive = consecutive + 1 if reached else 0
        elapsed = time.monotonic() - started
        event("position_feedback", targets=targets, pulses=measured, reached=reached,
              consecutive=consecutive, settling_ms=round(elapsed * 1000, 2))
        if consecutive >= 2:
            return measured
        if elapsed >= timeout:
            raise PositionNotReached(targets, measured)
        time.sleep(min(0.1, timeout - elapsed))


@dataclass(frozen=True)
class Calibration:
    pan_channel: int
    pan: tuple
    tilt: tuple
    home_on_start: bool = False

    def __post_init__(self):
        if type(self.pan_channel) is not int or self.pan_channel not in (0, 1):
            raise ValueError("水平轴 ID 必须是 0 或 1")
        for marks in (self.pan, self.tilt):
            if not isinstance(marks, (list, tuple)) or len(marks) != 3:
                raise ValueError("每轴需要三个有效的实测脉宽")
            neg, zero, pos = marks
            if (any(p is not None and type(p) is not int for p in (neg, pos)) or
                    type(zero) not in (int, float) or not math.isfinite(zero) or
                    not all(LOW <= p <= HIGH for p in marks if p is not None)):
                raise ValueError("端点须为整数脉宽，零点须为有效数值")
            if neg is not None and pos is not None and not min(neg, pos) < zero < max(neg, pos):
                raise ValueError("每轴零点必须严格位于两端之间")
        if type(self.home_on_start) is not bool:
            raise ValueError("启动回零设置无效")

    @property
    def complete(self):
        return all(p is not None for marks in (self.pan, self.tilt) for p in marks)

    @classmethod
    def load(cls, path):
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            return None
        if not isinstance(data, dict) or data.get("version") not in (1, 2):
            raise ValueError("标定文件格式错误")
        return cls(data.get("pan_channel"), data.get("pan"), data.get("tilt"),
                   data.get("home_on_start", False))

    def save(self, path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            try:
                json.dump(dict(version=2, **asdict(self)), f, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, path)
            finally:
                Path(f.name).unlink(missing_ok=True)


def target_pulse(value, marks):
    if not math.isfinite(value) or not -1 <= value <= 1:
        raise ValueError("每轴目标必须在 [-1, 1] 范围内")
    neg, zero, pos = marks
    end = neg if value < 0 else pos
    return round(zero + abs(value) * (end - zero))


class Controller:
    def __init__(self, device=DEFAULT_DEVICE, config=DEFAULT_CONFIG):
        self.device = device
        self.config = Path(config)

    def state(self):
        with open_port(self.device) as port:
            return port.pose(), Calibration.load(self.config)

    def move(self, pan, tilt):
        with open_port(self.device) as port:
            calibration = Calibration.load(self.config)
            if calibration is None or not calibration.complete:
                raise ValueError("尚未标定，请先记录两轴零点及端点")
            targets = [0, 0]
            axes = ((calibration.pan_channel, pan, calibration.pan),
                    (1 - calibration.pan_channel, tilt, calibration.tilt))
            for channel, value, marks in axes:
                targets[channel] = target_pulse(value, marks)
            initial = port.pose()
            for channel, _, marks in axes:
                if not min(marks) - TOLERANCE <= initial[channel] <= max(marks) + TOLERANCE:
                    raise ValueError(f"ID {channel:03d} 的实测位置超出已标定行程")
            return self._position(port, initial, targets)

    def home(self):
        with open_port(self.device) as port:
            return self.home_on_port(port)

    def home_on_port(self, port):
        """Use an already locked port, including the desktop calibration session."""
        calibration = Calibration.load(self.config)
        if calibration is None:
            raise ValueError("尚未确认两轴零位")
        targets = [0, 0]
        targets[calibration.pan_channel] = round(calibration.pan[1])
        targets[1 - calibration.pan_channel] = round(calibration.tilt[1])
        return self._position(port, port.pose(), targets)

    @staticmethod
    def _position(port, initial, targets):
        travel = max(abs(a - b) for a, b in zip(initial, targets))
        if not travel:
            return initial
        # One finite command per changed axis, capped at 250 pulse units/s.
        ms = max(350, travel * 4)
        for channel, target in enumerate(targets):
            if target != initial[channel]:
                port.send(channel, target, ms)
        time.sleep(ms / 1000)
        return wait_for_position(port, targets)
