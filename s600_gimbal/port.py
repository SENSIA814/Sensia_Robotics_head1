"""Yeahbot addressed 115200 8N1 bus used by the supplied gimbal."""
from contextlib import contextmanager
import fcntl
import os
import re
import select
import struct
import termios
import time
from .diagnostics import event

DEFAULT_DEVICE = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"
LOW, HIGH = 500, 2500
TOLERANCE = 15


@contextmanager
def open_port(device):
    event("serial_open_start", device=device)
    fd = os.open(device, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            event("serial_busy", device=device)
            raise RuntimeError("云台串口正在使用中") from exc
        settings = termios.tcgetattr(fd)
        settings[:6] = [0, 0, termios.CLOCAL | termios.CREAD | termios.CS8,
                        0, termios.B115200, termios.B115200]
        settings[6][termios.VMIN] = settings[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, settings)
        if not os.path.realpath(device).startswith("/dev/pts/"):
            mask = struct.pack("I", termios.TIOCM_DTR | termios.TIOCM_RTS)
            fcntl.ioctl(fd, termios.TIOCMBIC, mask)
        event("serial_open_done", device=device)
        yield Port(fd)
    finally:
        os.close(fd)
        event("serial_closed", device=device)


class Port:
    def __init__(self, fd):
        self.fd = fd

    def _write(self, frame):
        event("serial_tx", frame=frame.decode("ascii", errors="replace"))
        if os.write(self.fd, frame) != len(frame):
            raise OSError("串口写入不完整，请重新读取两轴位置")

    def read(self, channel):
        if channel not in (0, 1):
            raise ValueError("无效的舵机 ID")
        query = f"#{channel:03d}PRAD!".encode()
        pattern = rb"#%03dP([0-9]{3,4})!" % channel
        previous = None
        started = time.monotonic()
        for attempt in range(3):
            event("serial_query_start", channel=channel, attempt=attempt + 1)
            termios.tcflush(self.fd, termios.TCIFLUSH)
            self._write(query)
            deadline = time.monotonic() + 0.35
            quiet_deadline = deadline
            response = bytearray()
            while (delay := min(deadline, quiet_deadline) - time.monotonic()) > 0:
                if not select.select([self.fd], [], [], delay)[0]:
                    break
                chunk = os.read(self.fd, 512)
                if not chunk:
                    raise OSError("云台串口断开")
                response.extend(chunk)
                event("serial_rx", channel=channel, data=chunk.decode("ascii", errors="replace"),
                      elapsed_ms=round((time.monotonic() - started) * 1000, 2))
                # After a complete frame, allow 20 ms for trailing/duplicate data.
                # Slow or fragmented replies retain the full 350 ms deadline.
                clean = bytes(response).replace(query, b"").strip()
                quiet_deadline = min(deadline, time.monotonic() + 0.02) if re.fullmatch(pattern, clean) else deadline
            match = re.fullmatch(pattern, bytes(response).replace(query, b"").strip())
            if match and LOW <= (value := int(match[1])) <= HIGH:
                if previous is not None and abs(previous - value) <= TOLERANCE:
                    event("serial_query_done", channel=channel, pulse=value,
                          elapsed_ms=round((time.monotonic() - started) * 1000, 2))
                    return value
                previous = value
            else:
                previous = None
        event("serial_query_failed", channel=channel, response=bytes(response).decode(errors="replace"))
        raise RuntimeError(f"舵机 ID {channel:03d} 位置读回失败")

    def pose(self):
        return [self.read(0), self.read(1)]

    def send(self, channel, pulse, ms):
        if channel not in (0, 1) or not LOW <= pulse <= HIGH or not 1 <= ms <= 9999:
            raise ValueError("舵机命令超出协议范围")
        self._write(f"#{channel:03d}P{pulse:04d}T{ms:04d}!".encode())
        time.sleep(0.012)
