"""ROS 2 node. The serial bus is opened only while servicing a request."""
import json
import termios

import rclpy
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from s600_gimbal_interfaces.srv import GetState, SetPosition
from std_srvs.srv import Trigger

from .control import Calibration, Controller

STATE_SERVICE = "/s600/gimbal/get_state"
MOVE_SERVICE = "/s600/gimbal/set_position"
HOME_SERVICE = "/s600/gimbal/home"


class GimbalNode(Node):
    def __init__(self, controller):
        super().__init__("s600_gimbal")
        self.controller = controller
        group = ReentrantCallbackGroup()
        self.create_service(GetState, STATE_SERVICE, self.state, callback_group=group)
        self.create_service(SetPosition, MOVE_SERVICE, self.move, callback_group=group)
        self.create_service(Trigger, HOME_SERVICE, self.home, callback_group=group)
        self.home_timer = self.create_timer(5.0, self.startup_home)

    def state(self, request, response):
        try:
            pulses, calibration = self.controller.state()
            response.pulses = pulses
            response.calibrated = calibration is not None and calibration.complete
            response.pan_channel = -1
            if response.calibrated:
                response.pan_channel = calibration.pan_channel
                response.pan_marks, response.tilt_marks = calibration.pan, calibration.tilt
            response.success = True
        except (OSError, ValueError, RuntimeError, termios.error) as exc:
            response.message = str(exc)
        return response

    def home(self, request, response):
        try:
            response.message = json.dumps(self.controller.home())
            response.success = True
        except (OSError, ValueError, RuntimeError, termios.error) as exc:
            response.message = str(exc)
        return response

    def startup_home(self):
        try:
            calibration = Calibration.load(self.controller.config)
            if calibration and calibration.home_on_start:
                measured = self.controller.home()
                self.get_logger().info(f"启动回零完成，实测 {measured}")
            self.home_timer.cancel()
        except (OSError, ValueError, RuntimeError, termios.error) as exc:
            self.get_logger().warning(f"等待启动回零，{exc}")

    def move(self, request, response):
        try:
            response.pulses = self.controller.move(request.pan, request.tilt)
            response.success = True
        except (OSError, ValueError, RuntimeError, termios.error) as exc:
            response.message = str(exc)
        return response


def serve(device, config):
    rclpy.init(args=[])
    node = GimbalNode(Controller(device, config))
    executor = MultiThreadedExecutor(num_threads=2)
    executor.add_node(node)
    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
