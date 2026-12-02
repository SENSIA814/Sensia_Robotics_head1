import argparse
import json
import sys
import termios

from .control import DEFAULT_CONFIG
from .port import DEFAULT_DEVICE


def main():
    parser = argparse.ArgumentParser(description="S600 双轴云台")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("status", help="读取两个硬件 ID 的实时脉宽和标定状态")
    move = commands.add_parser("move", help="转到指定的两轴归一化位置，范围 [-1, 1]")
    move.add_argument("pan", type=float, help="水平归一化位置，+1 为已标定的正端点")
    move.add_argument("tilt", type=float, help="俯仰归一化位置，+1 为已标定的正端点")
    commands.add_parser("home", help="转到两轴已标定的零点")
    commands.add_parser("console", help="交互输入 status、move 水平 俯仰、home 或 quit")
    calibrator = commands.add_parser("calibrate", help="显式进入独立标定程序")
    calibrator.add_argument("--pan-channel", choices=(0, 1), type=int, default=0)
    server = commands.add_parser("serve", help="运行板端 ROS 2 节点")
    for entry in (calibrator, server):
        entry.add_argument("--device", default=DEFAULT_DEVICE)
        entry.add_argument("--config", default=str(DEFAULT_CONFIG))
    args = parser.parse_args()
    if args.command == "serve":
        from .node import serve
        serve(args.device, args.config)
        return
    if args.command == "calibrate":
        from .calibrate import calibrate
        calibrate(args.device, args.config, args.pan_channel)
        return
    from .client import GimbalClient
    with GimbalClient() as gimbal:
        if args.command in (None, "status"):
            print(json.dumps(gimbal.state(), ensure_ascii=False))
        elif args.command == "move":
            print(gimbal.move(args.pan, args.tilt))
        elif args.command == "home":
            print(gimbal.home())
        elif args.command == "console":
            print("输入 status、move 水平 俯仰、home 或 quit。两轴范围 [-1, 1]。")
            while True:
                try:
                    words = input("云台> ").split()
                except EOFError:
                    break
                try:
                    if words == ["quit"]:
                        break
                    if words == ["status"]:
                        print(json.dumps(gimbal.state(), ensure_ascii=False))
                    elif words == ["home"]:
                        print(gimbal.home())
                    elif len(words) == 3 and words[0] == "move":
                        print(gimbal.move(*words[1:]))
                    else:
                        print("可用命令为 status、move 水平 俯仰、home、quit")
                except (OSError, RuntimeError, ValueError) as exc:
                    print(exc, file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, termios.error) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
