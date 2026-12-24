#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export VIRAL_ACTION="${1:-install}"
exec python3 -B tools/manage.py "$@"
