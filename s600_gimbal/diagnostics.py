"""Bounded asynchronous event logs and UI stall stack captures."""
import atexit
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import faulthandler
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import queue
import resource
import sys
import threading
import time
import traceback
import uuid

_active = None
_request = ContextVar("gimbal_request", default=None)


def request_id():
    return _request.get() or uuid.uuid4().hex[:16]


def bind_request(value):
    return _request.set(value)


def reset_request(token):
    _request.reset(token)


def event(name, **fields):
    if _active:
        _active.emit(name, **fields)


class DiagnosticLog:
    def __init__(self, role, directory):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d_%H%M%S")
        self.session = f"{role}_{stamp}_{os.getpid()}_{uuid.uuid4().hex[:6]}"
        self.path = directory / (self.session + ".jsonl")
        self.stack_path = directory / (self.session + ".stacks.log")
        self.handler = RotatingFileHandler(self.path, maxBytes=4 * 1024 * 1024,
                                          backupCount=3, encoding="utf-8")
        self.messages = queue.Queue(maxsize=2048)
        self.stop = threading.Event()
        self.dropped = 0
        self.writer = threading.Thread(target=self.write, name="diagnostic-writer", daemon=True)
        self.writer.start()
        (directory / f"latest_{role}.txt").write_text(str(self.path) + "\n")

    def emit(self, name, **fields):
        record = dict(time=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="milliseconds"),
                      monotonic=time.monotonic(), session=self.session, pid=os.getpid(),
                      thread=threading.current_thread().name, request_id=_request.get(),
                      event=name, **fields)
        try:
            self.messages.put_nowait(json.dumps(record, ensure_ascii=False, default=str))
        except queue.Full:
            self.dropped += 1

    def write(self):
        while not self.stop.is_set() or not self.messages.empty():
            try:
                text = self.messages.get(timeout=0.2)
            except queue.Empty:
                continue
            self.handler.handle(logging.LogRecord("gimbal", logging.INFO, "", 0, text, (), None))

    def close(self):
        self.stop.set()
        self.writer.join(timeout=1)
        if not self.writer.is_alive():
            self.handler.close()


def setup(role, directory=None):
    global _active
    if _active:
        return _active
    if directory is None:
        directory = (Path(__file__).resolve().parent.parent / "diagnostics/s600_gimbal/logs"
                     if role == "pc" else Path.home() / ".local/state/s600_gimbal/logs")
    _active = DiagnosticLog(role, Path(directory))
    atexit.register(_active.close)
    sources = {}
    for name in ("app.py", "panel_backend.py", "panel_session.py", "port.py"):
        path = Path(__file__).with_name(name)
        if path.exists():
            sources[name] = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    event("session_start", python=sys.version, executable=sys.executable, source_hashes=sources)
    return _active


def exception_text():
    return traceback.format_exc()


class UiMonitor:
    def __init__(self, log):
        self.log = log
        self.stack_file = log.stack_path.open("a")
        faulthandler.enable(file=self.stack_file, all_threads=True)
        self.last_beat = time.monotonic()
        self.operation = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, name="ui-watchdog", daemon=True)
        self.thread.start()

    def beat(self):
        now = time.monotonic()
        gap = now - self.last_beat
        if gap > 2:
            event("ui_recovered", gap_seconds=round(gap, 3), operation=self.operation)
        self.last_beat = now
        # The C watchdog also works if a native call holds the Python GIL.
        faulthandler.dump_traceback_later(5, file=self.stack_file, repeat=False)

    def watch(self):
        previous = time.monotonic()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        cpu = usage.ru_utime + usage.ru_stime
        stalled = False
        captured_request = None
        while not self.stop.wait(0.5):
            now = time.monotonic()
            gap = now - self.last_beat
            if gap > 2 and not stalled:
                event("ui_stall", gap_seconds=round(gap, 3), operation=self.operation)
                stalled = True
            if gap < 1:
                stalled = False
            operation = self.operation
            if (operation and operation["trace_id"] != captured_request and
                    now - operation["started"] > 3):
                event("request_slow", operation=operation, ui_gap_seconds=round(gap, 3))
                faulthandler.dump_traceback(file=self.stack_file, all_threads=True)
                captured_request = operation["trace_id"]
            if now - previous >= 5:
                usage = resource.getrusage(resource.RUSAGE_SELF)
                current_cpu = usage.ru_utime + usage.ru_stime
                event("health", ui_gap_ms=round(gap * 1000), operation=self.operation,
                      cpu_percent=round((current_cpu - cpu) / (now - previous) * 100, 1),
                      peak_rss_kib=usage.ru_maxrss, load=os.getloadavg(), dropped_logs=self.log.dropped)
                previous, cpu = now, current_cpu

    def snapshot(self):
        event("manual_stall_marker", operation=self.operation)
        # Small stack dumps are written outside the UI thread.
        threading.Thread(target=faulthandler.dump_traceback,
                         kwargs=dict(file=self.stack_file, all_threads=True), daemon=True).start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=1)
        faulthandler.cancel_dump_traceback_later()
        faulthandler.disable()
        # Keep this descriptor alive until process exit for any in-flight snapshot.


def active_log():
    return _active
