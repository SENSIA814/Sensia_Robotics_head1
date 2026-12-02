#!/usr/bin/env bash
set -e
source "$(dirname -- "$0")/env.sh"
exec /usr/bin/python3 -u -m s600_gimbal.cli "$@"
