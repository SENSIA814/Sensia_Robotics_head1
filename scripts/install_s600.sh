#!/usr/bin/env bash
# Run on the S600 after installing ROS 2 Jazzy and colcon.
set -e
start_service=false
case "${1:-}" in
  --start) start_service=true ;;
  --help|-h)
    printf '%s\n' 'Usage: ./scripts/install_s600.sh [--start]' \
      'Installs to ~/s600_gimbal, builds ROS interfaces, enables the user service.' \
      '--start restarts the service now; saved home_on_start may move the gimbal.'
    exit 0 ;;
  '') ;;
  *) printf '%s\n' 'Unknown option. Use --help.' >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
  printf '%s\n' 'Too many arguments. Use --help.' >&2
  exit 2
fi
gimbal_source="$(cd -- "$(dirname -- "$0")/../s600_gimbal" && pwd)"
gimbal_target="$HOME/s600_gimbal"
source /opt/ros/jazzy/setup.bash
command -v colcon >/dev/null
/usr/bin/python3 - "$gimbal_source" "$gimbal_target" <<'PY'
from pathlib import Path
import shutil
import sys
source, target = map(Path, sys.argv[1:])
if source.resolve() != target.resolve():
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'build', 'install', 'log'))
PY
cd -- "$gimbal_target"
MAKEFLAGS=-j2 colcon build --base-paths interfaces --executor sequential
install -Dm644 s600-gimbal.service "$HOME/.config/systemd/user/s600-gimbal.service"
systemctl --user daemon-reload
systemctl --user enable s600-gimbal.service
if "$start_service"; then
  systemctl --user restart s600-gimbal.service
  systemctl --user --no-pager status s600-gimbal.service
fi
printf '%s\n' 'Installed. Calibration remains in ~/.config/s600_gimbal/calibration.json.' \
  'For boot startup without login, run: sudo loginctl enable-linger "$USER"' \
  'To load this version now: systemctl --user restart s600-gimbal.service'
