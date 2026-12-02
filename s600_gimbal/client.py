"""Synchronous Python API for processes running on the S600."""
import json
import rclpy
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from s600_gimbal_interfaces.srv import GetState, SetPosition
from std_srvs.srv import Trigger

from .node import HOME_SERVICE, MOVE_SERVICE, STATE_SERVICE


class GimbalClient:
    def __init__(self):
        self.context = Context()
        rclpy.init(args=[], context=self.context)
        self.node = Node("s600_gimbal_client", context=self.context, enable_rosout=False)
        self.executor = SingleThreadedExecutor(context=self.context)
        self.executor.add_node(self.node)
        self.state_client = self.node.create_client(GetState, STATE_SERVICE)
        self.move_client = self.node.create_client(SetPosition, MOVE_SERVICE)
        self.home_client = self.node.create_client(Trigger, HOME_SERVICE)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.executor.shutdown()
        self.node.destroy_node()
        self.context.try_shutdown()

    def _call(self, client, request):
        if not client.wait_for_service(timeout_sec=4):
            raise RuntimeError(f"ROS 服务不可用 {client.srv_name}")
        future = client.call_async(request)
        self.executor.spin_until_future_complete(future, timeout_sec=20)
        if not future.done():
            client.remove_pending_request(future)
            raise TimeoutError("等待云台响应超时，请通过 status 查询实测位置")
        result = future.result()
        if not result.success:
            raise RuntimeError(result.message)
        return result

    def state(self):
        r = self._call(self.state_client, GetState.Request())
        return dict(pulses_by_id=r.pulses.tolist(), calibrated=r.calibrated,
                    pan_channel=r.pan_channel if r.calibrated else None,
                    pan_marks=r.pan_marks.tolist() if r.calibrated else None,
                    tilt_marks=r.tilt_marks.tolist() if r.calibrated else None)

    def move(self, pan, tilt):
        request = SetPosition.Request(pan=float(pan), tilt=float(tilt))
        return self._call(self.move_client, request).pulses.tolist()

    def home(self):
        return json.loads(self._call(self.home_client, Trigger.Request()).message)
