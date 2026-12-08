# 🔊 SpeakKing — Free Offline Neural Text-to-Speech Reader

**SpeakKing** is a free, open-source, 100% offline neural text-to-speech reader and audio exporter for **Windows, macOS, and Linux**, pairing classic **Speakonia** controls with **PasteKing**'s clean theme, light/dark modes, and local-first philosophy.

Created by **David William Beck** · Co-Engineered with **Antigravity (Google DeepMind)**

---

## Why SpeakKing?

- **100% Offline & Private:** Powered locally by **Kokoro-82M (`kokoro-onnx`)** via ONNX Runtime. Zero subscriptions, zero character limits, zero cloud accounts, and zero telemetry.
- **54 Expressive Neural Voices:** British English (`George`, `Daniel`, `Emma`, `Alice`, `Fable`, `Lewis`, `Isabella`, `Lily`), American English, plus French, Spanish, Italian, Japanese, Mandarin, Portuguese, and Hindi, alongside a custom **Voice Blender**.
- **Speakonia-Style Split Workspace:** Classic menu bar, transport controls (`Play`, `Pause`, `Stop`), live karaoke sentence highlighting, collapsible `Speech Properties` (`Voice`, `Studio FP32` vs `Turbo INT8`, `Pitch`, `Speed`, live `Volume`), and a custom pronunciation **Lexicon**.
- **Clipboard Auto-Read (`Auto-Copy: ON`):** Copy text in any browser, PDF, or document to hear it read aloud automatically. Toggle it anytime on the toolbar and your preference persists across launches.
- **Chunked Offline Audio Export:** Save articles, manuscripts, or entire folders of `.txt` / `.md` chapters directly to **MP3, WAV, FLAC, or OGG** offline.
- **Markdown-Aware:** Automatically skips Mermaid/code blocks and reads clean prose from `.md`, `.txt`, and `.html` files.

---

## Quick Start

### Windows (End Users — Zero Setup)
1. Download and run **`SpeakKing_Setup_v1.0.0.exe`** (or extract **`SpeakKing_Portable_v1.0.0.zip`**) from the Releases page.
2. Double-click **SpeakKing** — everything, including Python, PortAudio, eSpeak-NG, and all 54 neural voices, is already bundled offline.

### macOS (Apple Silicon M1–M4 & Intel)
1. Install Python 3.12 (`brew install python@3.12 python-tk@3.12`) and `espeak-ng` (`brew install espeak-ng`) if not already present.
2. Extract `SpeakKing_Mac_Linux_v1.0.0.zip` and double-click **`SpeakKing_Mac.command`** (first run creates a local `.venv` and downloads the offline models once; every launch afterwards is instant and 100% offline).

### Linux (Ubuntu / Debian / Fedora / Arch)
1. Ensure Python 3.10–3.13, `python3-tk`, `libportaudio2`, and `espeak-ng` are installed (e.g., `sudo apt install python3-venv python3-tk libportaudio2 espeak-ng`).
2. Extract `SpeakKing_Mac_Linux_v1.0.0.zip`, mark executable (`chmod +x install_and_run_linux.sh`), and run `./install_and_run_linux.sh`. It creates a local `.venv`, downloads the models once, registers a desktop app menu entry, and launches SpeakKing.

### Running From Source (Any OS with Python 3.10–3.13)
```bash
pip install -r requirements.txt
python download_models.py
python python-file-speakking.pyw
```

---

## Companion Tool: PasteKing
Check out **PasteKing**, David William Beck's free, open-source clipboard & desktop shortcut companion that inspired SpeakKing's visual design:
- **PasteKing Blog & Guide:** [https://www.dwbeck.com/blog/pasteking.html](https://www.dwbeck.com/blog/pasteking.html)

---

## 💚 Support
SpeakKing is completely free to use, share, and modify. If it helps you read books, essays, or study notes more comfortably, a coffee is always appreciated, with absolutely no pressure:
- ☕ **PayPal:** [https://www.paypal.me/dwbeck](https://www.paypal.me/dwbeck)
- 🌐 **Website:** [https://www.dwbeck.com](https://www.dwbeck.com)
- 💬 **Feedback & Issues:** [GitHub Issues](https://github.com/WARTORIOUS/SpeakKing/issues)

---

## ⚖️ Disclaimer
SpeakKing is provided free of charge and is used entirely at your own risk. The developers assume no responsibility or liability for any issues arising from its use, including but not limited to data loss, audio file overwrites, or system changes. All speech synthesis executes locally offline without external telemetry.

© David William Beck & Antigravity — Free & Open Source (MIT License; Kokoro-82M model weights Apache 2.0)
