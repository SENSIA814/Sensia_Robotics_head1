#!/usr/bin/env bash
set -e
cd -- "$(dirname -- "$0")/.."
exec "${GIMBAL_PYTHON:-/usr/bin/python3}" -m s600_gimbal.transport "$@"
