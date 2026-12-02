"""Run on S600 after sourcing ~/s600_gimbal/env.sh; read-only by default."""
import argparse

from s600_gimbal.client import GimbalClient


def main():
    parser = argparse.ArgumentParser(description="S600 本机云台接口示例，默认只读取状态")
    parser.add_argument("--home", action="store_true", help="驱动两轴返回保存的零位")
    parser.add_argument("--pan", type=float, help="水平归一化绝对位置 [-1, 1]")
    parser.add_argument("--tilt", type=float, help="俯仰归一化绝对位置 [-1, 1]")
    args = parser.parse_args()
    if (args.pan is None) != (args.tilt is None):
        parser.error("定位时必须同时指定 --pan 和 --tilt")
    if args.home and args.pan is not None:
        parser.error("每次只选择回零或定位中的一种操作")
    with GimbalClient() as gimbal:
        if args.home:
            print(gimbal.home())
        elif args.pan is not None:
            print(gimbal.move(args.pan, args.tilt))
        else:
            print(gimbal.state())


if __name__ == "__main__":
    main()
