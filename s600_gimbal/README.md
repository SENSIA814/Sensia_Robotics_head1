# S600 云台运行包

本目录包含 PC 图形上位机、SSH 串口会话、ROS 2 服务、Python 客户端和显式标定程序。

完整工程说明见 [仓库 README](../README.md)。按目标选择：

- [PC 模拟教程](../docs/quickstart.md)
- [S600 部署与启动回零](../docs/deployment.md)
- [手动标定操作](../docs/calibration.md)
- [ROS 2、Python、CLI 接口](../docs/api.md)
- [日志与故障诊断](../docs/troubleshooting.md)

安装脚本将本目录部署到 S600 的 `~/s600_gimbal`。标定数据单独保存在 `~/.config/s600_gimbal/calibration.json`，不随代码分发。
