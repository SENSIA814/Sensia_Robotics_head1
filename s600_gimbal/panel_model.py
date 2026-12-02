"""Shared data for the desktop calibration panel."""
from dataclasses import dataclass

from .control import Calibration
from .port import LOW, HIGH


@dataclass
class Endpoints:
    minimum: int | None = None
    maximum: int | None = None
    reversed: bool = False

    zero: int | float | None = None

    def mark(self, name, pulse):
        if name not in ("minimum", "maximum", "zero"):
            raise ValueError("端点名称无效")
        if type(pulse) is not int or not LOW <= pulse <= HIGH:
            raise ValueError("端点脉宽无效")
        minimum = pulse if name == "minimum" else self.minimum
        maximum = pulse if name == "maximum" else self.maximum
        zero = pulse if name == "zero" else self.zero
        if minimum is not None and maximum is not None and minimum >= maximum:
            raise ValueError("最小值必须小于最大值，请检查两个端点")
        if zero is not None and ((minimum is not None and minimum >= zero) or
                                 (maximum is not None and maximum <= zero)):
            raise ValueError("最小值须小于零位，最大值须大于零位")
        setattr(self, name, pulse)

    def triplet(self):
        if self.zero is None:
            raise ValueError("请手动确认两轴零位")
        if self.reversed:
            return (self.maximum, self.zero, self.minimum)
        return (self.minimum, self.zero, self.maximum)


def manual_calibration(pan_channel, endpoints, home_on_start):
    return Calibration(pan_channel, endpoints[0].triplet(), endpoints[1].triplet(), home_on_start)
