"""Explicit SSH calibration endpoint. Holds the serial lock for the session."""
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time

# The SSH endpoint can be invoked directly, without loading ROS.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from s600_gimbal.control import Calibration, Controller, DEFAULT_CONFIG, PositionNotReached, wait_for_position
from s600_gimbal.port import DEFAULT_DEVICE, LOW, HIGH, open_port
from s600_gimbal.diagnostics import bind_request, event, exception_text, setup


def dispatch(port, request, config=DEFAULT_CONFIG):
    operation = request["operation"]
    if operation == "state":
        calibration = Calibration.load(config)
        return dict(pulses=port.pose(), calibration=asdict(calibration) if calibration else None)
    if operation == "home":
        return Controller(config=config).home_on_port(port)
    if operation == "move":
        channel, target = request["channel"], request["target"]
        if (type(channel) is not int or channel not in (0, 1) or
                type(target) is not int or not LOW <= target <= HIGH):
            raise ValueError("位置或通道超出范围")
        current = port.read(channel)
        ms = max(350, abs(current - target) * 4)
        if target != current:
            port.send(channel, target, ms)
            time.sleep(ms / 1000)
        targets = [None, None]
        targets[channel] = target
        return wait_for_position(port, targets)
    if operation == "save":
        calibration = Calibration(request["pan_channel"], request["pan"], request["tilt"],
                                  request.get("home_on_start", False))
        calibration.save(config)
        return str(config)
    raise ValueError("未知操作")


def main():
    setup("s600")
    try:
        with open_port(DEFAULT_DEVICE) as port:
            for line in sys.stdin:
                started = time.monotonic()
                try:
                    request = json.loads(line)
                    bind_request(str(request.get("request_id", "legacy"))[:100])
                    event("board_request_start", payload=request)
                    result = dispatch(port, request)
                    reply = dict(success=True, result=result)
                except PositionNotReached as exc:
                    event("board_position_not_reached", targets=exc.targets, pulses=exc.pulses)
                    reply = dict(success=False, message=str(exc), error_type="position_not_reached",
                                 targets=exc.targets, pulses=exc.pulses)
                except (ValueError, KeyError, TypeError) as exc:
                    event("board_request_error", traceback=exception_text())
                    reply = dict(success=False, message=str(exc))
                event("board_request_done", elapsed_ms=round((time.monotonic() - started) * 1000, 2),
                      reply=reply)
                print(json.dumps(reply), flush=True)
                event("board_reply_sent")
    except Exception as exc:
        event("board_session_error", traceback=exception_text())
        print(json.dumps(dict(success=False, message=str(exc))), flush=True)
        return 1
    event("board_session_end")
    return 0


if __name__ == "__main__":
    sys.exit(main())
