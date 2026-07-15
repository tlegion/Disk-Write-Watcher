#!/bin/zsh
# Double-click this file in Finder to start the Disk Write Watcher GUI.

set -u
cd "$(dirname "$0")"

if [[ -x ".venv/bin/python" ]]; then
  PYTHON=".venv/bin/python"
else
  if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3.11 or newer is required, but python3 was not found."
    echo "Install Python from https://www.python.org/downloads/macos/ and try again."
    read -k 1 "?Press any key to close..."
    exit 1
  fi

  echo "Preparing the project's Python environment..."
  python3 -m venv .venv || {
    echo "Could not create .venv. Python 3.11 or newer is required."
    read -k 1 "?Press any key to close..."
    exit 1
  }
  PYTHON=".venv/bin/python"
fi

if ! "$PYTHON" -c "import process_disk_write_watcher" >/dev/null 2>&1; then
  echo "Installing the project into .venv..."
  "$PYTHON" -m pip install -e . || {
    echo "Installation failed. Check your network connection and Python version."
    read -k 1 "?Press any key to close..."
    exit 1
  }
fi

exec "$PYTHON" -m process_disk_write_watcher.gui --root .
