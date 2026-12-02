# 接口参考

本页描述 S600 本机接口及 PC 的 SSH 命令行入口。所有位置返回值均为协议脉宽，按硬件 ID `000`、`001` 排列。轴名称与硬件 ID 由标定中的 `pan_channel` 对应。

## 环境与调用条件

每个 S600 调用终端先执行：

```bash
source ~/s600_gimbal/env.sh
```

该脚本加载 ROS 2 Jazzy、生成的接口和 Python 包。默认 `ROS_DOMAIN_ID=99`，`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`。环境变量已有值时保留已有值，客户端与节点必须使用相同 ROS 域。

图形标定会话持续占用串口。调用下面接口前关闭实机 GUI。接口使用同步请求反馈，没有轨迹流式控制或速度控制入口。

## ROS 2 服务

| 服务名 | 类型 | 行为 |
| --- | --- | --- |
| `/s600/gimbal/get_state` | `s600_gimbal_interfaces/srv/GetState` | 读取两路位置与完整标定状态 |
| `/s600/gimbal/set_position` | `s600_gimbal_interfaces/srv/SetPosition` | 将两轴移动到归一化绝对位置 |
| `/s600/gimbal/home` | `std_srvs/srv/Trigger` | 返回保存的两轴零位 |

### GetState

请求为空：

```bash
ros2 service call /s600/gimbal/get_state s600_gimbal_interfaces/srv/GetState '{}'
```

| 响应字段 | 类型 | 含义 |
| --- | --- | --- |
| `success` | `bool` | 本次读取是否成功 |
| `message` | `string` | 失败原因；成功时通常为空 |
| `pulses` | `int32[2]` | 按 ID 排列的位置，仅在 `success=true` 时有效 |
| `calibrated` | `bool` | 两轴的零位与全部端点是否齐全 |
| `pan_channel` | `int32` | 水平轴 ID，完整标定时有效，否则为 `-1` |
| `pan_marks` | `float64[3]` | 水平轴第一端点、零位、第二端点，完整标定时有效 |
| `tilt_marks` | `float64[3]` | 俯仰轴三个点，完整标定时有效 |

仅保存两轴零位时 `calibrated=false`，此时 `home` 仍可用，端点数组不能用于推断有效行程。

### SetPosition

请求 `pan`、`tilt` 均为 `float64`，必须有限且处于 `[-1, 1]`。下面命令会移动舵机：

```bash
ros2 service call /s600/gimbal/set_position \
  s600_gimbal_interfaces/srv/SetPosition '{pan: 0.25, tilt: -0.1}'
```

响应字段为 `bool success`、`string message`、`int32[2] pulses`。`success=true` 表示已取得目标位置反馈；`pulses` 仅在成功时有效。缺少完整标定、目标越界、初始位置超出标定行程、串口占用、读回失败或未到位时返回失败及原因。

零位两侧独立插值，正值向第二端点运动，负值向第一端点运动。物理方向由标定决定。`0.25` 表示从零位向第二端点走该侧行程的 25%，并非角度或速度。

### Home

请求为空。下面命令会将两轴移到已保存零位：

```bash
ros2 service call /s600/gimbal/home std_srvs/srv/Trigger '{}'
```

响应为 `bool success` 和 `string message`。成功时 `message` 是两路实测脉宽的 JSON 数组，失败时为错误原因。只需要两轴零位已保存，不要求端点齐全。

## Python 客户端

在 S600 已加载环境的终端运行：

```python
from s600_gimbal.client import GimbalClient

with GimbalClient() as gimbal:
    state = gimbal.state()
    print(state)
    # 以下两行会产生运动，按需启用：
    # measured = gimbal.home()
    # measured = gimbal.move(pan=0.25, tilt=-0.1)
```

| 方法 | 返回值 |
| --- | --- |
| `state()` | 字典，含 `pulses_by_id`、`calibrated`、`pan_channel`、`pan_marks`、`tilt_marks` |
| `home()` | `list[int]`，按 ID 排列的实测脉宽 |
| `move(pan, tilt)` | `list[int]`，按 ID 排列的实测脉宽 |

Python 状态在标定未完整时将 `pan_channel`、`pan_marks`、`tilt_marks` 返回为 `None`。`with` 退出时释放客户端 ROS 节点、执行器和上下文。

方法同步等待结果。服务发现等待最长 4 秒，响应等待最长 20 秒。服务缺失或服务返回失败时抛出 `RuntimeError`；等待响应超时抛出 `TimeoutError`。超时只表示客户端未取得结果，不保证板端动作停止，恢复后先调用 `state()`。

示例程序 [examples/local_client.py](../examples/local_client.py) 默认只读；使用 `--home` 或同时指定 `--pan`、`--tilt` 时才执行运动。

## 命令行入口

PC 通过 SSH 调用板端：

```bash
./云台控制.sh status
./云台控制.sh console
./云台控制.sh home
./云台控制.sh move 0.25 -0.1
./云台控制.sh calibrate --pan-channel 0
```

`home`、`move` 会驱动舵机，`calibrate` 显式进入交互标定。`console` 接受 `status`、`home`、`move 水平 俯仰`、`quit`。未指定子命令时默认读取状态。

S600 本机的等价入口为 `python3 -m s600_gimbal.cli` 或 `~/s600_gimbal/run.sh`。`serve` 与 `calibrate` 还接受 `--device PATH`、`--config PATH`，`serve` 用于启动 ROS 2 服务节点。

## 配置字段

配置路径为 `~/.config/s600_gimbal/calibration.json`。以下是字段说明用的合成示例，实际值应通过标定保存：

```json
{
  "version": 2,
  "pan_channel": 0,
  "pan": [1200, 1500, 1800],
  "tilt": [1300, 1500, 1700],
  "home_on_start": true
}
```

`pan_channel` 为 `0` 或 `1`；另一 ID 为俯仰轴。三个点按第一端点、零位、第二端点排列。端点为整数或暂未标定的 `null`，零位必须为有限数值且处于协议范围内；两个端点齐全时零位必须严格位于两端之间。GUI 新标定使用整数手动零位，兼容读取旧版数值零位。

保存采用临时文件与原子替换。每次控制请求重新读取配置，无需重启服务即可使用新标定。启动回零只在服务启动阶段执行；勾选后保存不会立即触发该动作。

| 环境变量 | 默认值 | 作用 |
| --- | --- | --- |
| `S600_HOST` | `s600` | PC SSH 目标主机 |
| `S600_USER` | `robot` | PC SSH 目标账号 |
| `S600_SSH_CONTROL_PATH` | `~/.ssh/s600-gimbal-%C` | PC SSH 复用套接字模板 |
| `GIMBAL_PYTHON` | `/usr/bin/python3` | PC 启动脚本使用的 Python |
| `ROS_DOMAIN_ID` | `99` | S600 ROS 2 域，节点与客户端须一致 |
| `ROS_AUTOMATIC_DISCOVERY_RANGE` | `LOCALHOST` | ROS 2 默认仅在板内发现 |

PC 图形界面 `--host`、`--user` 显式参数优先于对应环境变量。
