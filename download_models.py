import os
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(BASE_DIR, "models")

MODELS = [
    {
        "filename": "kokoro-v1.0.onnx",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx",
        "min_bytes": 300_000_000,
        "label": "Kokoro-82M Studio FP32 ONNX",
    },
    {
        "filename": "kokoro-v1.0.int8.onnx",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.int8.onnx",
        "min_bytes": 100_000_000,
        "label": "Kokoro-82M Turbo INT8 ONNX",
    },
    {
        "filename": "voices-v1.0.bin",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin",
        "min_bytes": 25_000_000,
        "label": "Kokoro-82M Voices Pack (54 Neural Voices)",
    },
]


def download_file(url: str, dest: str, min_bytes: int, label: str) -> None:
    if os.path.exists(dest) and os.path.getsize(dest) >= min_bytes:
        size_mb = os.path.getsize(dest) / (1024 * 1024)
        print(f"[OK] {label} already present ({size_mb:.1f} MB): {dest}")
        return

    tmp_dest = dest + ".part"
    headers = {"User-Agent": "SpeakKing-Downloader/1.0"}
    max_attempts = 3

    for attempt in range(1, max_attempts + 1):
        try:
            print(f"[Downloading {attempt}/{max_attempts}] {label} -> {os.path.basename(dest)}")
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                last_pct = -1
                with open(tmp_dest, "wb") as out:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        out.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = int(downloaded * 100 / total)
                            if pct >= last_pct + 10 or pct == 100:
                                last_pct = pct
                                print(
                                    f"  ... {pct}% ({downloaded / 1e6:.1f} / {total / 1e6:.1f} MB)",
                                    flush=True,
                                )
            actual = os.path.getsize(tmp_dest)
            if actual < min_bytes:
                raise RuntimeError(
                    f"Downloaded file {dest} too small ({actual} bytes < {min_bytes} bytes)"
                )
            if os.path.exists(dest):
                os.remove(dest)
            os.replace(tmp_dest, dest)
            print(f"[Done] {os.path.basename(dest)} ({actual / (1024 * 1024):.1f} MB)")
            return
        except (urllib.error.URLError, TimeoutError, RuntimeError, OSError) as exc:
            print(f"[Warn] Attempt {attempt} failed for {os.path.basename(dest)}: {exc}")
            if os.path.exists(tmp_dest):
                try:
                    os.remove(tmp_dest)
                except OSError:
                    pass
            if attempt == max_attempts:
                raise
            time.sleep(2 * attempt)


def main() -> int:
    os.makedirs(MODELS_DIR, exist_ok=True)
    for spec in MODELS:
        dest = os.path.join(MODELS_DIR, spec["filename"])
        download_file(spec["url"], dest, spec["min_bytes"], spec["label"])

    print("\nAll offline Kokoro-82M neural assets verified in:", MODELS_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
