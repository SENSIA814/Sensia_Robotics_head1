<p align="center">
  <img src="assets/readme/hero.svg" width="100%" alt="Sensia Robotics Head 1：在 PC 上标定双轴云台，在 S600 上通过 ROS 2 和 Python 控制">
</p>

# Sensia Robotics Head 1

面向 S600 的双自由度云台控制工程。PC 通过 SSH 操作滑块，手动确认两轴端点与零位；S600 通过 USB 串口执行位置指令，并向本机程序提供 ROS 2 服务和 Python 接口。

[快速开始](docs/quickstart.md) · [实机部署](docs/deployment.md) · [手动标定](docs/calibration.md) · [接口参考](docs/api.md) · [故障诊断](docs/troubleshooting.md) · [项目展示页](docs/showcase.md)

<p align="center">
  <img src="assets/readme/control-panel.png" width="100%" alt="PC 模拟模式的真实界面：两轴滑块、反馈脉宽、手动端点与零位记录，以及双轴回零按钮">
</p>

*上图为程序在模拟模式下运行的界面，展示值仅用于演示。*

## 从标定到程序调用

| 能力 | 实际行为 |
| --- | --- |
| PC 滑块控制 | 松开滑块后发送目标，支持输入脉宽和 ±1、±5 微调 |
| 手动六点标定 | 分别记录两轴的最小值、最大值与零位，零位独立确认 |
| 一键回零 | 双轴返回已保存零位；每轴按钮返回当前界面记录的零位 |
| 启动回零 | 保存启用设置后，S600 服务启动时执行回零 |
| 本机程序接入 | 通过 ROS 2 服务或同步 Python 客户端读取状态、回零、定位 |
| 卡顿诊断 | PC 与 S600 会话日志通过请求编号关联，记录耗时、反馈与异常 |

默认启动本地模拟。实机模式需要明确选择 `--mode ssh`。标定入口独立，程序不会自动寻找机械止点。

## 先运行模拟界面

PC 使用 Linux、Python 3.10 或更新版本、PyQt5 和 OpenSSH。下面以 Ubuntu／Debian 系统为例，在 PC 上执行：

```bash
git clone https://github.com/SENSIA814/Sensia_Robotics_head1.git
cd Sensia_Robotics_head1
sudo apt install python3-pyqt5 fonts-noto-cjk openssh-client
./启动云台上位机.sh
```

界面右上角显示 **PC 模拟运行**。拖动滑块、记录零位和端点、保存模拟标定后，即可试用双轴回零。模拟数据保存在本地，与 S600 的实机标定分开。

下一步按 [实机部署](docs/deployment.md) 配置 S600，再用 [手动标定](docs/calibration.md) 确认机构行程。

## S600 本机调用

S600 需已安装 ROS 2 Jazzy，并完成本工程部署。在板上执行：

```bash
source ~/s600_gimbal/env.sh
python3 - <<'PY'
from s600_gimbal.client import GimbalClient

with GimbalClient() as gimbal:
    print(gimbal.state())
    # 按需执行运动：
    # print(gimbal.home())
    # print(gimbal.move(pan=0.25, tilt=-0.1))
PY
```

`pan`、`tilt` 为 `[-1, 1]` 内的归一化位置。`-1`、`0`、`+1` 分别对应保存的第一个端点、手动零位、第二个端点。返回位置按硬件 ID `000`、`001` 排列，单位为协议脉宽。

**当前接口不使用角度。** 舵机型号和角度映射未经确认，不能将 `±1` 直接解释为水平 `±90°` 或俯仰 `±45°`。

## 控制链路

<p align="center">
  <img src="assets/readme/architecture.svg" width="100%" alt="PC 通过 SSH 连接 S600；图形标定会话或本机 ROS 2 服务获取串口锁，再经 USB 控制两路舵机并读取位置">
</p>

图形会话直接通过 SSH 调用板端标定接口。命令行及本机 Python 客户端调用 ROS 2 服务。两条路径使用同一份标定和串口互斥锁；调用 ROS 2 前应关闭实机图形窗口，释放其持有的串口。

## 文档导航

| 目标 | 文档 |
| --- | --- |
| 第一次运行并完成模拟标定 | [快速开始](docs/quickstart.md) |
| 安装板端服务、配置 SSH 与开机启动 | [实机部署](docs/deployment.md) |
| 确认轴映射、手动零位、最小值和最大值 | [标定操作](docs/calibration.md) |
| 查询 ROS 2、Python、CLI 和配置字段 | [接口参考](docs/api.md) |
| 分析未到位、连接失败或界面卡顿 | [故障诊断](docs/troubleshooting.md) |
| 理解位置映射、反馈确认与串口占用 | [架构说明](docs/architecture.md) |

## 验证与使用范围

```bash
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest discover \
  -s tests -p 'test_s600_gimbal*.py' -v
```

测试使用伪终端舵机总线、模拟界面和本地替代进程，覆盖标定保存、行程校验、反馈到位、未到位恢复与取消等待。默认跳过需要 ROS 2 接口构建环境的集成测试；启用方式见 [部署文档](docs/deployment.md#验证代码)。

板端串口协议为 115200、8N1，目标硬件 ID 为 `000` 和 `001`。`500–2500` 是协议允许的脉宽范围，实际机械行程须现场标定。程序针对当前 Linux／S600 控制链路实现，其他舵机协议和 Windows 原生上位机尚未验证。

“取消等待”结束通信等待，已发出的动作可能继续完成。软件回零与位置反馈不替代机构的独立断电或急停措施。

## 许可

当前仓库未附带开源许可证，ROS 接口包保留 `Proprietary` 声明。公开源码不代表授予开源许可；如需复用或分发，请与仓库维护者确认授权。
