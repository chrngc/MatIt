#!/bin/sh
export PYTHONPATH="/app/share/matit:/app/lib/matit-vendor${PYTHONPATH:+:$PYTHONPATH}"
exec python3 /app/share/matit/main.py "$@"
