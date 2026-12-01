#!/usr/bin/env bash
# Run this to wake JARVIS on macOS or Linux:  ./start_jarvis.sh
cd "$(dirname "$0")" || exit 1
[ -f .venv/bin/activate ] && source .venv/bin/activate
python3 jarvis.py "$@"
