"""Standalone OpenSSH transport; authentication is owned by the local SSH client."""
import argparse
import os
from pathlib import Path
import re

DEFAULT_HOST = "s600"
DEFAULT_USER = "robot"
DEFAULT_CONTROL_PATH = "~/.ssh/s600-gimbal-%C"


def connection_defaults():
    return (os.environ.get("S600_HOST", DEFAULT_HOST),
            os.environ.get("S600_USER", DEFAULT_USER))


def control_path():
    return os.path.expanduser(os.environ.get("S600_SSH_CONTROL_PATH", DEFAULT_CONTROL_PATH))


def destination(host, user):
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", host) or
            not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", user)):
        raise ValueError("Invalid SSH host or username")
    return user + "@" + host


def ssh_args(host, user):
    """Reuse a dedicated master when present, otherwise use existing SSH keys."""
    target = destination(host, user)
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=3",
            "-o", "ServerAliveCountMax=2", "-S", control_path(), target]


def main():
    host, user = connection_defaults()
    parser = argparse.ArgumentParser(description="建立云台专用 SSH 复用连接，不发送舵机动作")
    parser.add_argument("--host", default=host)
    parser.add_argument("--user", default=user)
    args = parser.parse_args()
    target = destination(args.host, args.user)
    path = control_path()
    Path(path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    print("建立 SSH 连接", target, "· ControlPath", path, flush=True)
    os.execvp("ssh", ["ssh", "-o", "ControlMaster=auto", "-o", "ControlPath=" + path,
                      "-o", "ControlPersist=8h", "-o", "StrictHostKeyChecking=ask",
                      "-o", "ConnectTimeout=6", "-fN", target])


if __name__ == "__main__":
    main()
