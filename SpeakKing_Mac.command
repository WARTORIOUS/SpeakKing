#!/usr/bin/env bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

find_python() {
    for candidate in /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.11 /usr/local/bin/python3.12 /usr/local/bin/python3.13 python3.12 python3.13 python3.11 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c "import sys; assert (3,10) <= sys.version_info[:2] < (3,14)" >/dev/null 2>&1; then
                command -v "$candidate"
                return 0
            fi
        fi
    done
    return 1
}

if [ ! -d ".venv" ]; then
    PY_BIN="$(find_python || true)"
    if [ -z "$PY_BIN" ]; then
        echo "SpeakKing requires Python 3.10-3.13 with Tkinter."
        echo "Install on macOS via Homebrew: brew install python@3.12 python-tk@3.12 espeak-ng"
        read -r -p "Press Return to exit..."
        exit 1
    fi
    echo "Setting up SpeakKing offline environment..."
    "$PY_BIN" -m venv .venv
    ".venv/bin/python" -m pip install --upgrade pip
    ".venv/bin/python" -m pip install -r requirements.txt
fi

if [ ! -f "models/kokoro-v1.0.onnx" ] || [ ! -f "models/voices-v1.0.bin" ]; then
    echo "Downloading Kokoro-82M offline neural voices (one-time setup)..."
    ".venv/bin/python" download_models.py
fi

".venv/bin/python" python-file-speakking.pyw "$@"
