"""Exercise the desktop calibration workflow with local simulation only."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5 import QtCore, QtGui, QtTest, QtWidgets

from s600_gimbal.app import GimbalWindow, STYLE
from s600_gimbal.control import Calibration, PositionNotReached, target_pulse
from s600_gimbal.panel_backend import Simulator
from s600_gimbal.panel_model import Endpoints


class GuiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.app.setFont(QtGui.QFont("Noto Sans CJK SC", 10))
        cls.app.setStyleSheet(STYLE)

    def wait_ready(self):
        deadline = time.monotonic() + 8
        while self.window.worker is not None or not self.window.ready:
            self.app.processEvents()
            if time.monotonic() > deadline:
                self.fail(self.window.statusBar().currentMessage())
            QtTest.QTest.qWait(20)

    def close_window(self):
        self.window.close()
        deadline = time.monotonic() + 3
        while not self.window.closed or self.window.worker is not None:
            self.app.processEvents()
            self.assertLess(time.monotonic(), deadline)
            QtTest.QTest.qWait(10)
        self.app.processEvents()

    def move_slider(self, axis, target):
        axis.slider.setValue(target)
        axis.slider.sliderReleased.emit()
        self.assertFalse(axis.mark_buttons[0].isEnabled())
        self.wait_ready()
        self.assertEqual(axis.pulse, target)

    def test_simulated_workflow_and_persistence(self):
        with tempfile.TemporaryDirectory() as directory, patch(
            "subprocess.Popen", side_effect=AssertionError("simulation must stay local")
        ):
            path = Path(directory) / "simulation.json"
            self.window = GimbalWindow(Simulator(path))
            self.window.show()
            self.app.processEvents()
            try:
                self.wait_ready()
                pan, tilt = self.window.axes
                self.assertFalse(self.window.save_button.isEnabled())
                for axis, low, high, zero in ((pan, 1300, 1701, 1470), (tilt, 1200, 1800, 1455)):
                    self.move_slider(axis, zero)
                    axis.zero_button.click()
                    self.move_slider(axis, low)
                    axis.mark_buttons[0].click()
                    self.move_slider(axis, high)
                    axis.mark_buttons[1].click()
                    axis.home.click()
                    self.wait_ready()
                self.assertEqual(pan.endpoints.zero, 1470)
                self.assertEqual(pan.pulse, 1470)
                self.assertEqual(tilt.pulse, 1455)
                self.window.save_button.click()
                self.wait_ready()
                saved = Calibration.load(path)
                self.assertEqual(saved.pan, [1300, 1470, 1701])
                self.assertTrue(saved.home_on_start)
                self.assertEqual(target_pulse(0, saved.pan), 1470)
                self.move_slider(pan, 1550)
                self.move_slider(tilt, 1550)
                self.window.home_all_button.click()
                self.wait_ready()
                self.assertEqual((pan.pulse, tilt.pulse), (1470, 1455))
                self.window.mode.setCurrentIndex(1)
                self.assertEqual((pan.slider.minimum(), pan.slider.maximum()), (1300, 1701))
                self.assertFalse(pan.mark_buttons[0].isEnabled())
                self.window.mode.setCurrentIndex(0)
                self.move_slider(pan, 1750)
                pan.mark_buttons[0].click()
                self.assertEqual(pan.endpoints.minimum, 1300)
                self.assertIn("最小值必须小于最大值", self.window.statusBar().currentMessage())
                pan.slider.setValue(1500)
                self.assertFalse(pan.mark_buttons[0].isEnabled())
                pan.slider.sliderReleased.emit()
                self.wait_ready()
                screenshot = Path("/tmp/s600_gimbal_gui_verified.png")
                self.window.grab().save(str(screenshot))
            finally:
                self.close_window()
            self.window = GimbalWindow(Simulator(path))
            self.window.show()
            self.app.processEvents()
            self.wait_ready()
            self.assertEqual(self.window.axes[0].endpoints.zero, 1470)
            self.close_window()

    def test_cancel_and_close_while_waiting(self):
        class SlowSimulator(Simulator):
            def move(self, channel, target):
                self.cancelled.wait(30)
                raise InterruptedError("已取消等待")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "simulation.json"
            Calibration(0, (1000, 1400, 1800), (1000, 1500, 1900)).save(path)
            self.window = GimbalWindow(SlowSimulator(path))
            self.window.show()
            self.app.processEvents()
            self.wait_ready()
            self.window.axes[0].jog_buttons[-1].click()
            QtTest.QTest.qWait(350)
            self.assertIn("秒", self.window.statusBar().currentMessage())
            self.assertTrue(self.window.cancel_button.isEnabled())
            self.window.cancel_button.click()
            while self.window.worker is not None:
                self.app.processEvents()
                QtTest.QTest.qWait(10)
            self.assertFalse(self.window.ready)
            self.window.refresh_button.click()
            self.wait_ready()
            self.window.startup_home.click()
            self.assertTrue(self.window.dirty)
            self.assertTrue(self.window.home_all_button.isEnabled())
            self.window.axes[0].jog_buttons[-1].click()
            started = time.monotonic()
            self.close_window()
            self.assertLess(time.monotonic() - started, 1.5)

    def test_not_reached_shows_feedback_and_keeps_controls_available(self):
        class FaultSimulator(Simulator):
            def home(self):
                self.position = [1464, 1595]
                raise PositionNotReached([1500, 1600], self.position.copy())

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "simulation.json"
            Calibration(0, (1000, 1500, 1900), (1250, 1600, 1850)).save(path)
            self.window = GimbalWindow(FaultSimulator(path))
            self.window.show()
            self.app.processEvents()
            self.wait_ready()
            self.window.home_all_button.click()
            self.wait_ready()
            self.assertEqual(self.window.pulses, [1464, 1595])
            self.assertTrue(self.window.axes[0].slider.isEnabled())
            self.assertTrue(self.window.home_all_button.isEnabled())
            self.assertTrue(self.window.error_label.isVisible())
            self.assertIn("未到位", self.window.error_label.text())
            self.window.grab().save("/tmp/s600_gimbal_not_reached.png")
            self.window.axes[0].jog_buttons[0].click()
            self.wait_ready()
            self.assertEqual(self.window.pulses[0], 1459)
            self.assertFalse(self.window.error_label.isVisible())
            self.close_window()

    def test_manual_zero_and_reversed_existing_calibration(self):
        endpoints = Endpoints(500, 2500, True, 1400)
        self.assertEqual(endpoints.triplet(), (2500, 1400, 500))
        endpoints.mark("maximum", 2400)
        self.assertEqual(endpoints.zero, 1400)
        with self.assertRaises(ValueError):
            endpoints.mark("zero", 2450)
        for value in (float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                Calibration(0, (500, value, 2500), (500, 1500, 2500))


if __name__ == "__main__":
    unittest.main()
