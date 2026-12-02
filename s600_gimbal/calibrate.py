"""Interactive measurement of both axes. Only explicitly invoked by the operator."""
from pathlib import Path
import time

from .control import Calibration, DEFAULT_CONFIG
from .port import DEFAULT_DEVICE, HIGH, LOW, open_port

MARKS = ("min", "zero", "max")
HELP = """show                     读取两路舵机当前位置和已记录的点
pan +5 / tilt -5         单轴点动，整数脉宽步长 1 至 25，正负表示脉宽增减
mark pan min|zero|max    记录水平负端点、手动零点或正端点
mark tilt min|zero|max   记录俯仰负端点、手动零点或正端点
save                     校验并保存两轴全部六个点
quit                     放弃本次记录，停在当前位置"""


def calibrate(device=DEFAULT_DEVICE, config=DEFAULT_CONFIG, pan_channel=0):
    """Hold the bus for one session and replace the config only on explicit save."""
    if pan_channel not in (0, 1):
        raise ValueError("水平轴 ID 必须是 0 或 1")
    channels = {"pan": pan_channel, "tilt": 1 - pan_channel}
    marks = {"pan": {}, "tilt": {}}
    with open_port(device) as port:
        print(f"按 ID 000、001 排列的实测脉宽 {port.pose()}。水平 ID {pan_channel}。")
        print(HELP)
        while True:
            try:
                words = input("标定> ").lower().split()
            except EOFError:
                return False
            if words == ["quit"]:
                return False
            if words == ["show"]:
                print("实测", port.pose(), "记录", marks)
            elif len(words) == 2 and words[0] in channels:
                try:
                    step = int(words[1])
                except ValueError:
                    step = 0
                if not 1 <= abs(step) <= 25:
                    print("步长须为 ±1 至 ±25 的整数")
                    continue
                channel = channels[words[0]]
                target = port.read(channel) + step
                if not LOW <= target <= HIGH:
                    print("该步超出协议范围")
                    continue
                port.send(channel, target, 350)
                time.sleep(0.35)
                print("目标", target, "实测", port.read(channel))
            elif (len(words) == 3 and words[0] == "mark" and
                  words[1] in channels and words[2] in MARKS):
                axis, mark = words[1:]
                marks[axis][mark] = port.read(channels[axis])
                print(axis, mark, marks[axis][mark])
            elif words == ["save"]:
                if not all(len(values) == 3 for values in marks.values()):
                    print("还需记录的点", [(a, m) for a in marks for m in MARKS if m not in marks[a]])
                    continue
                try:
                    previous = Calibration.load(Path(config))
                    measured = Calibration(pan_channel, *(tuple(marks[a][m] for m in MARKS)
                                                          for a in ("pan", "tilt")),
                                           home_on_start=previous.home_on_start if previous else False)
                except ValueError as exc:
                    print(exc)
                    continue
                measured.save(Path(config))
                print("已保存", config)
                return True
            else:
                print(HELP)
