"""Run the board CLI over the workstation's existing OpenSSH connection."""
import os
import shlex
import sys

from .transport import connection_defaults, ssh_args


def main():
    args = sys.argv[1:] or ["status"]
    if args[0] not in {"status", "move", "home", "console", "calibrate", "-h", "--help"}:
        sys.exit("用法：云台控制.sh [status|move 水平 俯仰|home|console|calibrate]")
    ssh = ssh_args(*connection_defaults())
    if sys.stdin.isatty():
        ssh[ssh.index("BatchMode=yes")] = "BatchMode=no"
    if sys.stdin.isatty() and args[0] in ("calibrate", "console"):
        ssh[ssh.index("-T")] = "-t"
    command = 'exec bash "$HOME/s600_gimbal/run.sh" ' + shlex.join(args)
    os.execvp("ssh", [*ssh, command])


if __name__ == "__main__":
    main()
