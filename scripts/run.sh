#!/bin/sh
# Run RouterForge from source (Linux/macOS).
cd "$(dirname "$0")/.." || exit 1
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -e '.[gui,secure,pdf]'; }
exec .venv/bin/python -m routerforge "${@:-gui}"
