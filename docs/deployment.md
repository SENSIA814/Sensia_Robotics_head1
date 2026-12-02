# 实机部署

本指南将程序安装到 S600，并让 PC 通过 SSH 使用上位机。PC 不需要安装 ROS 2。

## 准备环境

| 位置 | 需要的环境 |
| --- | --- |
| PC | Linux、Python ≥ 3.10、PyQt5、OpenSSH 客户端 |
| S600 | Linux、系统 Python 3、ROS 2 Jazzy、`colcon`、`rosidl_default_generators`、`rclpy`、`std_srvs` |
| 连接 | PC 能通过 SSH 登录 S600；S600 USB 串口连接双轴舵机 |

板端串口使用 Python 标准库 `termios`，无需安装 `pyserial`。当前默认设备是 `/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0`，通信参数为 115200、8N1，舵机 ID 为 `000`、`001`。

在 S600 确认串口存在并检查权限：

```bash
ls -l /dev/serial/by-id/
id
```

运行服务的用户需要对串口设备具有读写权限。若设备所属组为 `dialout`，可由管理员执行 `sudo usermod -aG dialout "$USER"`，随后重新登录使组成员资格生效。

默认设备路径集中在 `s600_gimbal/port.py` 的 `DEFAULT_DEVICE`。若 USB 适配器标识不同，部署前修改该路径，确保图形会话与 ROS 2 节点使用同一设备。单独启动节点时也可使用 `serve --device` 参数，但该参数不会改变图形标定会话的设备路径。

## 在 S600 安装

在 S600 的终端中执行：

```bash
git clone https://github.com/SENSIA814/Sensia_Robotics_head1.git
cd Sensia_Robotics_head1
./scripts/install_s600.sh
```

脚本将板端包复制到 `~/s600_gimbal`，构建 ROS 2 接口，安装并启用用户级 systemd 服务。它保留用户配置目录中的标定文件，默认不重启当前服务。

让用户服务在无人登录时也随系统启动：

```bash
sudo loginctl enable-linger "$USER"
loginctl show-user "$USER" -p Linger
```

返回 `Linger=yes` 表示已启用。随后启动服务：

```bash
systemctl --user start s600-gimbal.service
systemctl --user status s600-gimbal.service --no-pager
```

如果板上已有标定且 `home_on_start` 为 `true`，这一步会驱动云台返回保存的零位。新安装且没有标定文件时不会执行回零。

可用 `./scripts/install_s600.sh --start` 一次完成安装并重启服务；它同样会应用已有的启动回零设置。

## 配置 PC 的 SSH

在 PC 仓库目录执行以下命令，将示例主机替换为 S600 的实际地址。`192.0.2.10` 是文档示例地址，不能直接用于连接。

```bash
export S600_HOST=192.0.2.10
export S600_USER=robot
./scripts/authorize_ssh.sh
```

首次连接时按终端提示确认主机指纹、输入 SSH 密码或解锁密钥。这个命令只建立连接，不发送舵机动作。默认保存最长 8 小时的 SSH 复用连接，套接字模板为 `~/.ssh/s600-gimbal-%C`。

这两个环境变量同时供图形界面、远程 CLI 和授权脚本使用。默认主机与用户为 `s600`、`robot`。也可使用显式参数：

```bash
./scripts/authorize_ssh.sh --host 192.0.2.10 --user robot
./启动云台上位机.sh --mode ssh --host 192.0.2.10 --user robot
```

需要自定义复用套接字时设置 `S600_SSH_CONTROL_PATH`，授权与运行程序必须使用同一个值。

## 启动实机上位机

SSH 配置完成后，在同一 PC 终端执行：

```bash
./启动云台上位机.sh --mode ssh
```

界面右上角应显示 **SSH 实机**，反馈位置应来自板端读取。按 [现场标定步骤](calibration.md) 操作。GUI 会话持有串口，使用 ROS 2 或 CLI 前先关闭该窗口。

## 验证板端接口

关闭实机 GUI 后，在 S600 执行只读查询：

```bash
source ~/s600_gimbal/env.sh
ros2 service call /s600/gimbal/get_state s600_gimbal_interfaces/srv/GetState '{}'
```

`success: true` 表示读取成功。未完成全部六点标定时 `calibrated: false`，这不代表已经保存的零位无效。

PC 也可通过 SSH 查询同一接口：

```bash
./云台控制.sh status
```

## 确认启动回零

1. 在 GUI 中确认两轴零位，勾选 **S600 启动后回到已保存零位**，点击 **保存标定**。
2. 关闭实机 GUI，释放串口。
3. 在 S600 核对已保存设置和服务状态。

```bash
cat ~/.config/s600_gimbal/calibration.json
systemctl --user is-enabled s600-gimbal.service
loginctl show-user "$USER" -p Linger
```

配置应包含 `home_on_start: true`，服务应为 `enabled`，用户应为 `Linger=yes`。服务启动约 5 秒后尝试回零；USB 或串口暂不可用时每 5 秒重试。

需要现场验证时，确认云台可以运动，再执行下面的重启。重启会加载最新配置并可能产生动作：

```bash
systemctl --user restart s600-gimbal.service
journalctl --user -u s600-gimbal.service -n 30 --no-pager
```

日志中的 **启动回零完成** 及实测值表示该次回零成功。这里的“上电回零”依赖 S600 操作系统、用户服务、USB 和舵机供电就绪，并非舵机仅通电就自行寻找零点。

## 更新代码

在 S600 关闭标定会话后执行：

```bash
cd ~/Sensia_Robotics_head1
git pull --ff-only
systemctl --user stop s600-gimbal.service
./scripts/install_s600.sh --start
```

用户标定保存在 `~/.config/s600_gimbal/calibration.json`，不在代码仓库或构建目录中。更新不覆盖该文件。服务重启时仍按保存的 `home_on_start` 设置执行。

## 验证代码

在仓库根目录运行无需硬件的测试：

```bash
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest discover \
  -s tests -p 'test_s600_gimbal*.py' -v
```

ROS 2 集成测试默认跳过。如果当前机器具备 Jazzy、已构建本工程接口和 PyQt5，可加载环境后启用它：

```bash
source ~/s600_gimbal/env.sh
GIMBAL_TEST_ROS=1 QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest discover \
  -s tests -p 'test_s600_gimbal*.py' -v
```

集成测试使用独立 ROS 域与伪终端总线，不连接物理舵机。代码测试不能代替对真实机构行程和供电条件的验证。
