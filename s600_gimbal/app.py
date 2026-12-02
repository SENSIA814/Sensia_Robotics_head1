"""Desktop pan/tilt calibration. Launches in local simulation by default."""
import argparse
import sys
import time
import traceback

from PyQt5 import QtCore, QtGui, QtWidgets

from .panel_backend import Simulator, SSHBackend, SIMULATION_CONFIG
from .panel_model import Endpoints, manual_calibration
from .port import LOW, HIGH
from .control import PositionNotReached
from .transport import connection_defaults
from .diagnostics import UiMonitor, active_log, bind_request, event, exception_text, request_id, setup


STYLE = """
QWidget { color: #233a44; font-size: 14px; }
QMainWindow { background: #eef2f4; }
QFrame#card { background: white; border: 1px solid #d8e1e5; border-radius: 12px; }
QLabel#title { font-size: 27px; font-weight: 600; }
QLabel#subtitle { color: #637581; }
QLabel#axis { font-size: 21px; font-weight: 600; }
QLabel#position { font-size: 40px; font-weight: 600; color: #087f83; }
QLabel#badge { color: #087f83; background: #d7eeed; padding: 7px 16px; border-radius: 8px; }
QPushButton { background: #f6f8fa; border: 1px solid #cad6dc; border-radius: 6px; padding: 9px 14px; }
QPushButton:hover { background: #e5f0f2; border-color: #087f83; }
QPushButton:pressed { background: #c9e5e5; }
QPushButton:disabled { color: #9cabb2; background: #f5f7f8; border-color: #e3e8eb; }
QPushButton#primary { background: #087f83; color: white; border: 0; }
QPushButton#primary:disabled { background: #a8c2c5; }
QSpinBox, QComboBox { background: white; border: 1px solid #cad6dc; border-radius: 5px; padding: 6px; }
QSlider::groove:horizontal { height: 6px; background: #dce6eb; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #19898b; border-radius: 3px; }
QSlider::handle:horizontal { width: 20px; margin: -8px 0; background: #087f83; border-radius: 10px; }
QStatusBar { background: white; border-top: 1px solid #d8e1e5; padding: 6px; }
"""


def label(text, name=None):
    widget = QtWidgets.QLabel(text)
    if name:
        widget.setObjectName(name)
    return widget


class RequestWorker(QtCore.QThread):
    completed = QtCore.pyqtSignal(str, object)
    failed = QtCore.pyqtSignal(object)

    def __init__(self, backend, operation, args, parent):
        super().__init__(parent)
        self.backend, self.operation, self.args = backend, operation, args
        self.trace_id = request_id()

    def run(self):
        bind_request(self.trace_id)
        event("worker_start", operation=self.operation, arguments=self.args)
        try:
            result = getattr(self.backend, self.operation)(*self.args)
            event("worker_done", operation=self.operation, result=result)
            self.completed.emit(self.operation, result)
        except Exception as exc:
            event("worker_failed", operation=self.operation, traceback=exception_text())
            self.failed.emit(exc)


class AxisCard(QtWidgets.QFrame):
    move_requested = QtCore.pyqtSignal(int, int)
    mark_requested = QtCore.pyqtSignal(int, str)
    home_requested = QtCore.pyqtSignal(int)

    def __init__(self, index, title):
        super().__init__()
        self.index, self.pulse = index, 1500
        self.endpoints = Endpoints()
        self.setObjectName("card")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 24)
        layout.setSpacing(17)
        heading = QtWidgets.QHBoxLayout()
        heading.addWidget(label(title, "axis"))
        heading.addStretch()
        self.channel = label(f"ID {index:03d}", "subtitle")
        heading.addWidget(self.channel)
        layout.addLayout(heading)
        layout.addWidget(label("反馈位置 · 脉宽", "subtitle"))
        self.feedback = label("—", "position")
        layout.addWidget(self.feedback)
        target = QtWidgets.QHBoxLayout()
        target.addWidget(label("目标"))
        self.target = QtWidgets.QSpinBox()
        self.target.setRange(LOW, HIGH)
        self.target.setValue(1500)
        self.target.setKeyboardTracking(False)
        target.addWidget(self.target, 1)
        self.apply_button = QtWidgets.QPushButton("移动到目标")
        self.apply_button.clicked.connect(self.send)
        target.addWidget(self.apply_button)
        layout.addLayout(target)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(LOW, HIGH)
        self.slider.setValue(1500)
        self.slider.setMinimumHeight(34)
        self.slider.valueChanged.connect(self.target.setValue)
        self.target.valueChanged.connect(self.slider.setValue)
        self.slider.sliderReleased.connect(self.send)
        self.target.lineEdit().returnPressed.connect(self.send)
        layout.addWidget(self.slider)
        self.bounds = label("500                                       2500", "subtitle")
        layout.addWidget(self.bounds)
        steps = QtWidgets.QHBoxLayout()
        self.jog_buttons = []
        for step in (-5, -1, 1, 5):
            button = QtWidgets.QPushButton(f"{step:+d}")
            button.clicked.connect(lambda checked=False, n=step: self.jog(n))
            self.jog_buttons.append(button)
            steps.addWidget(button)
        layout.addLayout(steps)
        layout.addSpacing(5)
        records = QtWidgets.QGridLayout()
        self.minimum = label("—")
        self.maximum = label("—")
        self.zero = label("—")
        self.mark_buttons = []
        for row, (name, text, value) in enumerate((
            ("minimum", "记录最小值", self.minimum), ("maximum", "记录最大值", self.maximum)
        )):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(lambda checked=False, n=name: self.mark_requested.emit(self.index, n))
            self.mark_buttons.append(button)
            records.addWidget(button, row, 0)
            records.addWidget(value, row, 1)
        self.zero_button = QtWidgets.QPushButton("确认当前位置为零位")
        self.zero_button.clicked.connect(lambda: self.mark_requested.emit(self.index, "zero"))
        records.addWidget(self.zero_button, 2, 0)
        records.addWidget(self.zero, 2, 1)
        records.setColumnStretch(1, 1)
        layout.addLayout(records)
        self.home = QtWidgets.QPushButton("回到零位")
        self.home.clicked.connect(lambda: self.home_requested.emit(self.index))
        layout.addWidget(self.home)
        self.relative = label("等待记录两端", "subtitle")
        layout.addWidget(self.relative)

    def send(self):
        self.move_requested.emit(self.index, self.target.value())

    def jog(self, step):
        value = max(self.slider.minimum(), min(self.slider.maximum(), self.pulse + step))
        self.target.setValue(value)
        self.send()

    def show_marks(self):
        points = self.endpoints
        self.minimum.setText("—" if points.minimum is None else str(points.minimum))
        self.maximum.setText("—" if points.maximum is None else str(points.maximum))
        self.zero.setText("—" if points.zero is None else f"{points.zero:g}")
        self.relative.setText("等待手动确认零位" if points.zero is None else
                              f"相对零位 {self.pulse - points.zero:+g}")

    def set_feedback(self, pulse):
        self.pulse = pulse
        self.feedback.setText(str(pulse))
        self.target.setValue(pulse)
        self.show_marks()

    def update_controls(self, ready, calibration_mode):
        points = self.endpoints
        lo, hi = LOW, HIGH
        if not calibration_mode and points.minimum is not None and points.maximum is not None:
            lo, hi = points.minimum, points.maximum
        self.slider.setRange(lo, hi)
        self.target.setRange(lo, hi)
        self.bounds.setText(f"{lo}   ← 脉宽减小                              脉宽增大 →   {hi}")
        for widget in (self.slider, self.target, self.apply_button, *self.jog_buttons):
            widget.setEnabled(ready)
        for widget in self.mark_buttons:
            widget.setEnabled(ready and calibration_mode and self.target.value() == self.pulse)
        self.zero_button.setEnabled(ready and calibration_mode and self.target.value() == self.pulse)
        self.home.setEnabled(ready and points.zero is not None)


class GimbalWindow(QtWidgets.QMainWindow):
    def __init__(self, backend=None, hardware=False):
        super().__init__()
        self.backend = backend or Simulator()
        self.hardware = hardware
        self.worker = None
        self.ready = False
        self.dirty = False
        self.saved_calibration = None
        self.closing = self.closed = False
        self.log = active_log()
        self.monitor = UiMonitor(self.log) if self.log else None
        self.heartbeat = QtCore.QTimer(self)
        if self.monitor:
            self.heartbeat.setInterval(500)
            self.heartbeat.timeout.connect(self.monitor.beat)
            self.heartbeat.start()
        self.setWindowTitle("S600 云台上位机" + (" · 实机" if hardware else " · 模拟运行"))
        self.resize(1080, 820)
        self.setMinimumWidth(930)
        container = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(container)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(18)
        heading = QtWidgets.QHBoxLayout()
        heading.addWidget(label("双轴云台控制", "title"))
        heading.addStretch()
        heading.addWidget(label("SSH 实机" if hardware else "PC 模拟运行", "badge"))
        outer.addLayout(heading)
        self.error_label = label("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("background: #fff1d6; color: #824b00; padding: 10px; border-radius: 5px;")
        self.error_label.hide()
        outer.addWidget(self.error_label)
        outer.addWidget(label("拖动滑块并松开后移动，到位后分别手动确认最小值、最大值和零位。", "subtitle"))
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.addWidget(label("工作模式"))
        self.mode = QtWidgets.QComboBox()
        self.mode.addItems(["端点标定", "行程控制"])
        self.mode.currentIndexChanged.connect(self.change_mode)
        toolbar.addWidget(self.mode)
        toolbar.addStretch()
        toolbar.addWidget(label("轴映射"))
        self.mapping = QtWidgets.QComboBox()
        self.mapping.addItems(["水平 000 / 俯仰 001", "水平 001 / 俯仰 000"])
        self.mapping.currentIndexChanged.connect(self.remap)
        toolbar.addWidget(self.mapping)
        outer.addLayout(toolbar)
        self.home_all_button = QtWidgets.QPushButton("回到零点（双轴）")
        self.home_all_button.setObjectName("primary")
        self.home_all_button.clicked.connect(lambda: self.start_request("home"))
        toolbar.insertWidget(2, self.home_all_button)
        cards = QtWidgets.QHBoxLayout()
        cards.setSpacing(20)
        self.axes = [AxisCard(0, "水平轴"), AxisCard(1, "俯仰轴")]
        for axis in self.axes:
            axis.move_requested.connect(self.move)
            axis.mark_requested.connect(self.mark)
            axis.home_requested.connect(self.home)
            axis.target.valueChanged.connect(self.refresh)
            cards.addWidget(axis)
        outer.addLayout(cards, 1)
        bottom = QtWidgets.QHBoxLayout()
        self.refresh_button = QtWidgets.QPushButton("读取位置")
        self.refresh_button.clicked.connect(lambda: self.start_request("state"))
        bottom.addWidget(self.refresh_button)
        self.cancel_button = QtWidgets.QPushButton("取消等待")
        self.cancel_button.clicked.connect(self.cancel_request)
        bottom.addWidget(self.cancel_button)
        self.reset_button = QtWidgets.QPushButton("清除端点记录")
        self.reset_button.clicked.connect(self.reset_marks)
        bottom.addWidget(self.reset_button)
        self.startup_home = QtWidgets.QCheckBox("S600 启动后回到已保存零位")
        self.startup_home.setChecked(True)
        self.startup_home.toggled.connect(self.changed)
        bottom.addWidget(self.startup_home)
        bottom.addStretch()
        self.save_button = QtWidgets.QPushButton("保存标定" if hardware else "保存模拟标定")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save)
        bottom.addWidget(self.save_button)
        outer.addLayout(bottom)
        marker = QtWidgets.QPushButton("标记卡顿")
        marker.setEnabled(self.monitor is not None)
        marker.clicked.connect(self.mark_stall)
        heading.insertWidget(1, marker)
        copy_log = QtWidgets.QPushButton("复制日志位置")
        copy_log.setEnabled(self.log is not None)
        copy_log.clicked.connect(self.copy_log_path)
        heading.insertWidget(2, copy_log)
        self.setCentralWidget(container)
        self.statusBar().showMessage("正在初始化")
        self.pulses = [1500, 1500]
        self.elapsed = QtCore.QElapsedTimer()
        self.wait_timer = QtCore.QTimer(self)
        self.wait_timer.setInterval(200)
        self.wait_timer.timeout.connect(self.show_wait)
        self.refresh()
        QtCore.QTimer.singleShot(0, lambda: self.start_request("state"))
        event("gui_created", hardware=hardware)

    def channel(self, index):
        return self.mapping.currentIndex() if index == 0 else 1 - self.mapping.currentIndex()

    def refresh(self):
        available = self.ready and self.worker is None
        calibration_mode = self.mode.currentIndex() == 0
        for axis in self.axes:
            axis.update_controls(available, calibration_mode)
        zeros_ready = all(axis.endpoints.zero is not None for axis in self.axes)
        self.save_button.setEnabled(available and zeros_ready and self.dirty)
        self.home_all_button.setEnabled(available and self.saved_calibration is not None)
        self.reset_button.setEnabled(available and calibration_mode)
        self.mapping.setEnabled(available and calibration_mode and
                                all(a.endpoints.minimum is None and a.endpoints.maximum is None for a in self.axes))
        self.mode.setEnabled(available)
        self.startup_home.setEnabled(available)
        self.refresh_button.setEnabled(self.worker is None)
        self.cancel_button.setEnabled(self.worker is not None and not self.closing)

    def start_request(self, operation, *args):
        if self.worker is not None:
            event("gui_request_ignored_busy", operation=operation)
            return
        self.backend.cancelled.clear()
        self.worker = RequestWorker(self.backend, operation, args, self)
        event("gui_request_start", operation=operation, arguments=args, trace_id=self.worker.trace_id)
        if self.monitor:
            self.monitor.operation = dict(operation=operation, trace_id=self.worker.trace_id,
                                          started=time.monotonic())
        self.worker.completed.connect(self.completed)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.finished)
        self.waiting_message = {"move": "正在移动并等待反馈", "home": "两轴正在返回已保存零位",
                               "state": "正在读取位置", "save": "正在保存标定",
                               "close": "正在断开连接"}[operation]
        self.elapsed.start()
        self.wait_timer.start()
        self.show_wait()
        self.refresh()
        self.worker.start()

    def completed(self, operation, result):
        event("gui_result", operation=operation, elapsed_ms=self.elapsed.elapsed(),
              trace_id=self.worker.trace_id, result=result)
        if operation == "close":
            self.closed = True
            return
        self.ready = True
        self.error_label.hide()
        if operation == "state":
            self.pulses = result["pulses"]
            calibration = result["calibration"]
            self.saved_calibration = calibration
            if calibration and not self.dirty:
                blocker = QtCore.QSignalBlocker(self.mapping)
                self.mapping.setCurrentIndex(calibration.pan_channel)
                del blocker
                for axis, marks in zip(self.axes, (calibration.pan, calibration.tilt)):
                    reversed_axis = marks[0] is not None and marks[2] is not None and marks[0] > marks[2]
                    axis.endpoints = Endpoints(marks[2] if reversed_axis else marks[0],
                                               marks[0] if reversed_axis else marks[2],
                                               reversed_axis, marks[1])
                blocker = QtCore.QSignalBlocker(self.startup_home)
                self.startup_home.setChecked(calibration.home_on_start)
                del blocker
        elif operation in ("move", "home"):
            self.pulses = result
        elif operation == "save":
            self.saved_calibration = manual_calibration(
                self.mapping.currentIndex(), [a.endpoints for a in self.axes],
                self.startup_home.isChecked())
            self.dirty = False
            self.statusBar().showMessage("已保存到 " + result)
            return
        for i, axis in enumerate(self.axes):
            axis.channel.setText(f"ID {self.channel(i):03d}")
            axis.set_feedback(self.pulses[self.channel(i)])
        self.statusBar().showMessage({"move": "已到位，可记录端点",
                                     "home": "两轴已回到保存的零位",
                                     "state": "位置已更新"}[operation])

    def failed(self, error):
        message = str(error)
        event("gui_error", message=message, elapsed_ms=self.elapsed.elapsed(),
              trace_id=self.worker.trace_id)
        self.ready = isinstance(error, PositionNotReached)
        if self.ready:
            self.pulses = error.pulses
            for i, axis in enumerate(self.axes):
                axis.set_feedback(self.pulses[self.channel(i)])
            self.error_label.setText(message + "。已更新实测位置，可继续微调或再次回零。")
        else:
            self.error_label.setText(message + "。可点击“读取位置”恢复连接。")
        self.error_label.show()
        self.statusBar().showMessage(message)

    def finished(self):
        event("gui_request_finished", operation=self.worker.operation, trace_id=self.worker.trace_id,
              ready=self.ready, closing=self.closing)
        if self.monitor:
            self.monitor.operation = None
        self.wait_timer.stop()
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.refresh()
        if self.closing:
            QtCore.QTimer.singleShot(0, self.close)

    def show_wait(self):
        self.statusBar().showMessage(f"{self.waiting_message} · {self.elapsed.elapsed() / 1000:.1f} 秒")

    def cancel_request(self):
        event("gui_cancel", trace_id=self.worker.trace_id if self.worker else None)
        self.wait_timer.stop()
        self.backend.cancelled.set()
        self.cancel_button.setEnabled(False)
        self.statusBar().showMessage("正在取消等待，已发送的本次动作可能仍在完成")

    def move(self, index, target):
        if not self.ready or self.worker:
            return
        axis = self.axes[index]
        if not axis.slider.minimum() <= target <= axis.slider.maximum():
            self.statusBar().showMessage("目标超出当前行程")
            return
        self.start_request("move", self.channel(index), int(target))

    def mark(self, index, name):
        event("gui_mark", axis=index, mark=name, pulses=self.pulses, ready=self.ready,
              busy=self.worker is not None)
        if not self.ready or self.worker or self.mode.currentIndex() != 0:
            return
        axis = self.axes[index]
        if axis.target.value() != axis.pulse:
            return
        try:
            axis.endpoints.mark(name, axis.pulse)
        except ValueError as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.dirty = True
        axis.show_marks()
        self.statusBar().showMessage("已记录当前位置，请保存标定以应用到 S600")
        self.refresh()

    def home(self, index):
        zero = self.axes[index].endpoints.zero
        if zero is not None:
            self.move(index, round(zero))

    def save(self):
        calibration = manual_calibration(self.mapping.currentIndex(), [a.endpoints for a in self.axes],
                                         self.startup_home.isChecked())
        self.start_request("save", calibration)

    def changed(self):
        self.dirty = True
        self.refresh()

    def reset_marks(self):
        for axis in self.axes:
            axis.endpoints = Endpoints(reversed=axis.endpoints.reversed, zero=axis.endpoints.zero)
            axis.show_marks()
        self.dirty = True
        self.refresh()
        self.statusBar().showMessage("已清除当前界面中的端点记录")

    def change_mode(self, mode):
        event("gui_mode", mode=mode)
        if mode and any(a.endpoints.zero is None or a.endpoints.minimum is None or
                        a.endpoints.maximum is None for a in self.axes):
            self.mode.setCurrentIndex(0)
            self.statusBar().showMessage("请先记录两轴的最小值、最大值和零位")
        self.refresh()

    def remap(self):
        event("gui_axis_mapping", pan_channel=self.mapping.currentIndex())
        self.axes[0].endpoints, self.axes[1].endpoints = self.axes[1].endpoints, self.axes[0].endpoints
        self.dirty = True
        for i, axis in enumerate(self.axes):
            axis.channel.setText(f"ID {self.channel(i):03d}")
            axis.set_feedback(self.pulses[self.channel(i)])
        self.refresh()

    def closeEvent(self, event):
        if self.closed:
            self.heartbeat.stop()
            if self.monitor:
                self.monitor.close()
            event.accept()
            return
        self.closing = True
        event.ignore()
        if self.worker is not None:
            self.cancel_request()
            return
        self.start_request("close")

    def mark_stall(self):
        event("gui_stall_marker", pulses=self.pulses, ready=self.ready,
              busy=self.worker is not None, targets=[a.target.value() for a in self.axes])
        self.monitor.snapshot()
        self.statusBar().showMessage("已标记卡顿并记录线程堆栈")

    def copy_log_path(self):
        QtWidgets.QApplication.clipboard().setText(str(self.log.path))
        self.statusBar().showMessage("日志位置已复制 · " + str(self.log.path))


def main():
    host, user = connection_defaults()
    parser = argparse.ArgumentParser(description="PC 双轴滑块与端点标定界面")
    parser.add_argument("--mode", choices=("simulation", "ssh"), default="simulation")
    parser.add_argument("--host", default=host)
    parser.add_argument("--user", default=user)
    parser.add_argument("--simulation-config", default=str(SIMULATION_CONFIG))
    args = parser.parse_args()
    log = setup("pc")
    print("上位机日志", log.path, flush=True)
    event("launch_options", mode=args.mode, host=args.host)
    def exception_hook(kind, value, tb):
        event("uncaught_exception", traceback="".join(traceback.format_exception(kind, value, tb)))
        sys.__excepthook__(kind, value, tb)
    sys.excepthook = exception_hook
    QtCore.qInstallMessageHandler(lambda kind, context, message: event("qt_message", kind=int(kind),
                                                                      message=message))
    app = QtWidgets.QApplication(sys.argv[:1])
    app.setFont(QtGui.QFont("Noto Sans CJK SC", 10))
    app.setStyleSheet(STYLE)
    backend = SSHBackend(args.host, args.user) if args.mode == "ssh" else Simulator(args.simulation_config)
    window = GimbalWindow(backend, hardware=args.mode == "ssh")
    window.show()
    code = app.exec_()
    event("gui_exit", code=code)
    log.close()
    sys.exit(code)


if __name__ == "__main__":
    main()
