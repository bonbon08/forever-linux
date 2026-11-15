#!/bin/sh
exec python3 "$(dirname "$(readlink -f "$0")")/bin/forever.py" gui amiga
