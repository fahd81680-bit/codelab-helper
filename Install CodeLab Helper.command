#!/bin/sh
# One-time setup for the CodeLab Draft Chrome extension. Double-click to run; safe to run again.
cd "$(dirname "$0")" || exit 1
/usr/bin/python3 -m codelab_assistant.install_helper
echo
echo "Done. You can close this window."
