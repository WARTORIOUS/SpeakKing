import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
import sounddevice as sd
import soundfile as sf
from kokoro_onnx import Kokoro

SAMPLE_RATE = 24000
BLOCK_FRAMES = 1200  # 50 ms blocks at 24 kHz for responsive volume/pause/stop

CURATED_VOICES: list[tuple[str, str, str]] = [
    # British English (listed first)
    ("bm_george", "British Male #1, George (en-GB)", "en-gb"),
    ("bm_daniel", "British Male #2, Daniel (en-GB)", "en-gb"),
    ("bm_fable", "British Male #3, Fable (en-GB)", "en-gb"),
    ("bm_lewis", "British Male #4, Lewis (en-GB)", "en-gb"),
    ("bf_emma", "British Female #1, Emma (en-GB)", "en-gb"),
    ("bf_alice", "British Female #2, Alice (en-GB)", "en-gb"),
    ("bf_isabella", "British Female #3, Isabella (en-GB)", "en-gb"),
    ("bf_lily", "British Female #4, Lily (en-GB)", "en-gb"),
    # American English
    ("am_michael", "American Male #1, Michael (en-US)", "en-us"),
    ("am_adam", "American Male #2, Adam (en-US)", "en-us"),
    ("am_fenrir", "American Male #3, Fenrir (en-US)", "en-us"),
    ("am_liam", "American Male #4, Liam (en-US)", "en-us"),
    ("am_onyx", "American Male #5, Onyx (en-US)", "en-us"),
    ("am_puck", "American Male #6, Puck (en-US)", "en-us"),
    ("am_echo", "American Male #7, Echo (en-US)", "en-us"),
    ("am_eric", "American Male #8, Eric (en-US)", "en-us"),
    ("am_santa", "American Male #9, Santa (en-US)", "en-us"),
    ("af_heart", "American Female #1, Heart (en-US)", "en-us"),
    ("af_bella", "American Female #2, Bella (en-US)", "en-us"),
    ("af_sarah", "American Female #3, Sarah (en-US)", "en-us"),
    ("af_nova", "American Female #4, Nova (en-US)", "en-us"),
    ("af_nicole", "American Female #5, Nicole (en-US)", "en-us"),
    ("af_sky", "American Female #6, Sky (en-US)", "en-us"),
    ("af_alloy", "American Female #7, Alloy (en-US)", "en-us"),
    ("af_aoede", "American Female #8, Aoede (en-US)", "en-us"),
    ("af_jessica", "American Female #9, Jessica (en-US)", "en-us"),
    ("af_kore", "American Female #10, Kore (en-US)", "en-us"),
    ("af_river", "American Female #11, River (en-US)", "en-us"),
]

LANG_PREFIX_MAP = {
    "a": ("en-us", "American"),
    "b": ("en-gb", "British"),
    "e": ("es", "Spanish"),
    "f": ("fr-fr", "French"),
    "h": ("hi", "Hindi"),
    "i": ("it", "Italian"),
    "j": ("ja", "Japanese"),
    "p": ("pt-br", "Portuguese"),
    "z": ("cmn", "Mandarin"),
}


@dataclass
class SpeechSegment:
    index: int
    start_offset: int
    end_offset: int
    raw_text: str
    spoken_text: str


def infer_lang_from_voice_id(voice_id: str) -> str:
    if not voice_id:
        return "en-gb"
    prefix = voice_id[0].lower()
    if prefix in LANG_PREFIX_MAP:
        return LANG_PREFIX_MAP[prefix][0]
    return "en-gb"


def format_extra_voice_label(voice_id: str) -> tuple[str, str]:
    lang = infer_lang_from_voice_id(voice_id)
    prefix = voice_id[0].lower() if voice_id else "b"
    region = LANG_PREFIX_MAP.get(prefix, ("en-gb", "International"))[1]
    gender_ch = voice_id[1].lower() if len(voice_id) > 1 else ""
    gender = "Female" if gender_ch == "f" else ("Male" if gender_ch == "m" else "Voice")
    name_part = voice_id.split("_", 1)[1].replace("_", " ").title() if "_" in voice_id else voice_id
    return f"{region} {gender}, {name_part} ({lang})", lang


def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = [
        r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def supports_mp3_export() -> bool:
    try:
        if "MP3" in sf.available_formats():
            return True
    except Exception:
        pass
    return find_ffmpeg() is not None


def resample_audio_fft(samples: np.ndarray, ratio: float) -> np.ndarray:
    """Bandlimited pure-NumPy Fourier sinc resampling (eliminates SciPy dependency)."""
    n_in = len(samples)
    if n_in < 16 or abs(ratio - 1.0) < 1e-4:
        return samples.astype(np.float32)
    n_out = max(1, int(round(n_in * ratio)))
    if n_out == n_in:
        return samples.astype(np.float32)

    spec = np.fft.rfft(samples.astype(np.float64))
    out_spec = np.zeros(n_out // 2 + 1, dtype=np.complex128)
    copy_bins = min(len(spec), len(out_spec))
    out_spec[:copy_bins] = spec[:copy_bins]
    # Keep Nyquist bin real-valued when n_out is even and truncated
    if n_out % 2 == 0 and len(out_spec) <= len(spec):
        out_spec[-1] = out_spec[-1].real
    resampled = np.fft.irfft(out_spec, n=n_out) * (n_out / float(n_in))
    return resampled.astype(np.float32)


def load_lexicon(lexicon_path: str) -> list[dict]:
    if not os.path.exists(lexicon_path):
        return []
    try:
        with open(lexicon_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        if isinstance(data, list):
            return [entry for entry in data if isinstance(entry, dict) and entry.get("find")]
    except Exception:
        pass
    return []


def save_lexicon(lexicon_path: str, entries: list[dict]) -> None:
    os.makedirs(os.path.dirname(lexicon_path), exist_ok=True)
    with open(lexicon_path, "w", encoding="utf-8") as fp:
        json.dump(entries, fp, indent=2, ensure_ascii=False)


def apply_lexicon(text: str, lexicon: list[dict]) -> str:
    result = text
    for entry in lexicon:
        find_str = str(entry.get("find", "")).strip()
        replace_str = str(entry.get("replace", ""))
        if not find_str:
            continue
        case_sensitive = bool(entry.get("case_sensitive", False))
        whole_word = bool(entry.get("whole_word", True))
        pattern = re.escape(find_str)
        if whole_word:
            pattern = rf"(?<!\w){pattern}(?!\w)"
        flags = 0 if case_sensitive else re.IGNORECASE
        result = re.sub(pattern, lambda _m: replace_str, result, flags=flags)
    return result


def clean_markdown_segment(segment: str) -> str:
    text = segment
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://([^\s)>]+)", r"\1", text)
    if re.match(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*$", text):
        return ""
    if re.match(r"^\s*[-*_—–=]{3,}\s*$", text):
        return ""
    if "|" in text:
        parts = [p.strip() for p in text.strip().strip("|").split("|")]
        parts = [p for p in parts if p and not re.match(r"^:?-{2,}:?$", p)]
        text = ", ".join(parts)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"^\s{0,3}>\s?", "", text)
    text = re.sub(r"^\s*[-*•+]\s+", "", text)
    text = text.replace("`", "")
    text = re.sub(r"\*{1,3}|_{1,3}|~~", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not re.search(r"[A-Za-z0-9\u00C0-\u024F\u4E00-\u9FFF\u3040-\u30FF]", text):
        return ""
    return text


def clean_plain_segment(segment: str) -> str:
    text = re.sub(r"\s+", " ", segment).strip()
    if not re.search(r"[A-Za-z0-9\u00C0-\u024F\u4E00-\u9FFF\u3040-\u30FF]", text):
        return ""
    return text


def segment_text(
    text: str,
    base_offset: int = 0,
    clean_markdown: bool = True,
    lexicon: list[dict] | None = None,
) -> list[SpeechSegment]:
    """Split text into sentence-level SpeechSegments preserving exact editor offsets."""
    if not text:
        return []

    segments: list[SpeechSegment] = []
    lex = lexicon or []

    line_spans: list[tuple[int, int, str]] = []
    pos = 0
    in_fence = False
    for raw_line in text.splitlines(keepends=True):
        line_start = pos
        line_end = pos + len(raw_line)
        pos = line_end
        stripped = raw_line.strip()
        if clean_markdown and stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if clean_markdown and in_fence:
            continue
        if stripped:
            line_spans.append((line_start, line_end, raw_line))

    sentence_end_re = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"\'(\[“‘#*])|(?<=[.!?]["”’\')\]])\s+')
    max_chunk_chars = 360

    for line_start, _line_end, raw_line in line_spans:
        line_content = raw_line.rstrip("\r\n")
        if not line_content.strip():
            continue

        sub_spans: list[tuple[int, int]] = []
        last_idx = 0
        for m in sentence_end_re.finditer(line_content):
            end_idx = m.start()
            if end_idx > last_idx:
                sub_spans.append((last_idx, end_idx))
            last_idx = m.end()
        if last_idx < len(line_content):
            sub_spans.append((last_idx, len(line_content)))

        final_spans: list[tuple[int, int]] = []
        for s_start, s_end in sub_spans:
            if s_end - s_start <= max_chunk_chars:
                final_spans.append((s_start, s_end))
                continue
            cur = s_start
            while s_end - cur > max_chunk_chars:
                window = line_content[cur : cur + max_chunk_chars]
                split_match = None
                for cm in re.finditer(r"[,;:]\s+|\s+", window):
                    if cm.end() >= 120:
                        split_match = cm
                cut = cur + split_match.end() if split_match else cur + max_chunk_chars
                final_spans.append((cur, cut))
                cur = cut
            if cur < s_end:
                final_spans.append((cur, s_end))

        for s_start, s_end in final_spans:
            raw_chunk = line_content[s_start:s_end]
            leading_ws = len(raw_chunk) - len(raw_chunk.lstrip())
            trailing_ws = len(raw_chunk) - len(raw_chunk.rstrip())
            abs_start = base_offset + line_start + s_start + leading_ws
            abs_end = base_offset + line_start + s_end - trailing_ws
            if abs_end <= abs_start:
                continue

            trimmed_raw = raw_chunk.strip()
            spoken = (
                clean_markdown_segment(trimmed_raw)
                if clean_markdown
                else clean_plain_segment(trimmed_raw)
            )
            if not spoken:
                continue
            if lex:
                spoken = apply_lexicon(spoken, lex)
                spoken = re.sub(r"\s+", " ", spoken).strip()
            if not spoken:
                continue

            segments.append(
                SpeechSegment(
                    index=len(segments),
                    start_offset=abs_start,
                    end_offset=abs_end,
                    raw_text=trimmed_raw,
                    spoken_text=spoken,
                )
            )

    return segments


class TTSEngine:
    """Thread-safe offline Kokoro-82M neural TTS engine with pitch/speed DSP and streaming playback."""

    def __init__(self, models_dir: str, data_dir: str):
        self.models_dir = models_dir
        self.data_dir = data_dir
        self.lexicon_path = os.path.join(data_dir, "lexicon.json")

        self._model_lock = threading.Lock()
        self._kokoro: Kokoro | None = None
        self._loaded_tier: str | None = None

        self.event_queue: queue.Queue[tuple] = queue.Queue()
        self.lexicon: list[dict] = load_lexicon(self.lexicon_path)
        self.custom_voices: dict[str, dict] = {}

        self._play_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._skip_delta = 0
        self._skip_lock = threading.Lock()
        self._volume = 1.0
        self._state = "stopped"

    @property
    def state(self) -> str:
        return self._state

    @property
    def volume(self) -> float:
        return self._volume

    def set_volume(self, value: float) -> None:
        self._volume = float(np.clip(value, 0.0, 1.5))

    def reload_lexicon(self) -> list[dict]:
        self.lexicon = load_lexicon(self.lexicon_path)
        return self.lexicon

    def set_custom_voices(self, custom_voices: dict[str, dict]) -> None:
        self.custom_voices = dict(custom_voices or {})

    def model_paths_for_tier(self, tier: str) -> tuple[str, str]:
        voices_path = os.path.join(self.models_dir, "voices-v1.0.bin")
        int8_path = os.path.join(self.models_dir, "kokoro-v1.0.int8.onnx")
        fp32_path = os.path.join(self.models_dir, "kokoro-v1.0.onnx")
        if tier == "int8" and os.path.exists(int8_path):
            model_path = int8_path
        elif os.path.exists(fp32_path):
            model_path = fp32_path
        else:
            model_path = int8_path
        return model_path, voices_path

    def ensure_loaded(self, tier: str = "fp32") -> Kokoro:
        with self._model_lock:
            if self._kokoro is not None and self._loaded_tier == tier:
                return self._kokoro
            model_path, voices_path = self.model_paths_for_tier(tier)
            if not os.path.exists(model_path):
                raise FileNotFoundError(
                    f"Offline model file not found:\n{model_path}\n\nRun download_models.py first."
                )
            if not os.path.exists(voices_path):
                raise FileNotFoundError(
                    f"Offline voice weights not found:\n{voices_path}\n\nRun download_models.py first."
                )
            self._kokoro = Kokoro(model_path, voices_path)
            self._loaded_tier = tier
            return self._kokoro

    def list_voices(self, tier: str = "fp32") -> list[tuple[str, str, str]]:
        kokoro = self.ensure_loaded(tier)
        available = set(kokoro.get_voices())

        entries: list[tuple[str, str, str]] = []
        seen: set[str] = set()

        for vid, label, lang in CURATED_VOICES:
            if vid in available:
                entries.append((vid, label, lang))
                seen.add(vid)

        for vid in sorted(available):
            if vid not in seen:
                label, lang = format_extra_voice_label(vid)
                entries.append((vid, label, lang))
                seen.add(vid)

        for blend_id, spec in sorted(self.custom_voices.items()):
            label = spec.get("label") or f"Custom Blend: {blend_id}"
            lang = spec.get("lang") or infer_lang_from_voice_id(spec.get("voice_a", "bm_george"))
            entries.append((blend_id, f"[Blend] {label}", lang))

        return entries

    def _resolve_voice(self, kokoro: Kokoro, voice_id: str) -> tuple[str | np.ndarray, str]:
        if voice_id in self.custom_voices:
            spec = self.custom_voices[voice_id]
            va = spec.get("voice_a", "bm_george")
            vb = spec.get("voice_b", "bf_emma")
            alpha = float(np.clip(spec.get("weight_a", 0.5), 0.0, 1.0))
            style_a = kokoro.get_voice_style(va)
            style_b = kokoro.get_voice_style(vb)
            blended = (alpha * style_a) + ((1.0 - alpha) * style_b)
            lang = spec.get("lang") or infer_lang_from_voice_id(va)
            return blended.astype(np.float32), lang

        available = kokoro.get_voices()
        if voice_id not in available:
            fallback = "bm_george" if "bm_george" in available else available[0]
            return fallback, infer_lang_from_voice_id(fallback)
        return voice_id, infer_lang_from_voice_id(voice_id)

    def synthesize_chunk(
        self,
        text: str,
        voice_id: str = "bm_george",
        speed: float = 1.0,
        pitch_semitones: float = 0.0,
        tier: str = "fp32",
    ) -> tuple[np.ndarray, int]:
        """Synthesise a text chunk offline with independent pitch & speed control."""
        kokoro = self.ensure_loaded(tier)
        voice_arg, lang = self._resolve_voice(kokoro, voice_id)

        target_speed = float(np.clip(speed, 0.5, 2.0))
        pitch_st = float(np.clip(pitch_semitones, -6.0, 6.0))

        def _run_kokoro(spd: float) -> tuple[np.ndarray, int]:
            try:
                return kokoro.create(text, voice=voice_arg, speed=spd, lang=lang)
            except Exception:
                return kokoro.create(text, voice=voice_arg, speed=spd, lang="en-gb")

        if abs(pitch_st) < 0.05:
            samples, sr = _run_kokoro(target_speed)
            return np.asarray(samples, dtype=np.float32), int(sr)

        p = 2.0 ** (pitch_st / 12.0)
        desired_kokoro_speed = target_speed / p
        kokoro_speed = float(np.clip(desired_kokoro_speed, 0.5, 2.0))
        samples, sr = _run_kokoro(kokoro_speed)
        samples = np.asarray(samples, dtype=np.float32)

        ratio = 1.0 / p
        if abs(desired_kokoro_speed - kokoro_speed) > 0.01:
            ratio *= kokoro_speed / desired_kokoro_speed

        samples = resample_audio_fft(samples, ratio)
        peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
        if peak > 0.99:
            samples = samples * (0.98 / peak)
        return samples, int(sr)

    def _emit(self, event_name: str, *payload) -> None:
        self.event_queue.put((event_name, *payload))

    def start_playback(
        self,
        segments: list[SpeechSegment],
        voice_id: str,
        speed: float,
        pitch_semitones: float,
        volume: float,
        tier: str = "fp32",
        start_index: int = 0,
    ) -> None:
        self.stop()
        if not segments:
            return

        self.set_volume(volume)
        self._stop_event.clear()
        self._pause_event.clear()
        with self._skip_lock:
            self._skip_delta = 0

        self._state = "loading"
        self._emit("state", "loading")

        def worker() -> None:
            try:
                self.ensure_loaded(tier)
            except Exception as exc:
                self._state = "stopped"
                self._emit("error", str(exc))
                self._emit("state", "stopped")
                return

            total = len(segments)
            idx = max(0, min(start_index, total - 1))

            while 0 <= idx < total and not self._stop_event.is_set():
                audio_cache: dict[int, tuple[np.ndarray, int]] = {}
                prefetched: queue.Queue[tuple[int, np.ndarray | Exception, int]] = queue.Queue(maxsize=2)
                gen_stop = threading.Event()

                def producer(start_i: int) -> None:
                    cur_i = start_i
                    while cur_i < total and not self._stop_event.is_set() and not gen_stop.is_set():
                        seg = segments[cur_i]
                        try:
                            wav, sr = self.synthesize_chunk(
                                seg.spoken_text,
                                voice_id=voice_id,
                                speed=speed,
                                pitch_semitones=pitch_semitones,
                                tier=tier,
                            )
                            pause_samples = np.zeros(int(sr * 0.14), dtype=np.float32)
                            wav = np.concatenate([wav, pause_samples])
                            while not self._stop_event.is_set() and not gen_stop.is_set():
                                try:
                                    prefetched.put((cur_i, wav, sr), timeout=0.1)
                                    break
                                except queue.Full:
                                    continue
                        except Exception as exc:
                            try:
                                prefetched.put((cur_i, exc, SAMPLE_RATE), timeout=0.2)
                            except queue.Full:
                                pass
                            break
                        cur_i += 1

                prod_thread = threading.Thread(target=producer, args=(idx,), daemon=True)
                prod_thread.start()

                restarted = False
                stream: sd.OutputStream | None = None
                try:
                    stream = sd.OutputStream(
                        samplerate=SAMPLE_RATE,
                        channels=1,
                        dtype="float32",
                        blocksize=BLOCK_FRAMES,
                    )
                    stream.start()
                    self._state = "playing"
                    self._emit("state", "playing")

                    while idx < total and not self._stop_event.is_set():
                        with self._skip_lock:
                            delta = self._skip_delta
                            self._skip_delta = 0
                        if delta != 0:
                            idx = max(0, min(total - 1, idx + delta))
                            restarted = True
                            break

                        item = None
                        if idx in audio_cache:
                            wav, sr = audio_cache.pop(idx)
                        else:
                            while not self._stop_event.is_set():
                                with self._skip_lock:
                                    delta = self._skip_delta
                                    if delta != 0:
                                        self._skip_delta = 0
                                        idx = max(0, min(total - 1, idx + delta))
                                        restarted = True
                                        break
                                try:
                                    item = prefetched.get(timeout=0.05)
                                    break
                                except queue.Empty:
                                    continue
                            if restarted or self._stop_event.is_set():
                                break
                            assert item is not None
                            item_idx, wav_or_err, sr = item
                            if isinstance(wav_or_err, Exception):
                                raise wav_or_err
                            if item_idx != idx:
                                audio_cache[item_idx] = (wav_or_err, sr)
                                continue
                            wav = wav_or_err

                        seg = segments[idx]
                        self._emit("chunk", idx, total, seg.start_offset, seg.end_offset)

                        cursor = 0
                        n_samples = len(wav)
                        while cursor < n_samples and not self._stop_event.is_set():
                            with self._skip_lock:
                                delta = self._skip_delta
                                if delta != 0:
                                    self._skip_delta = 0
                                    idx = max(0, min(total - 1, idx + delta))
                                    restarted = True
                                    break
                            if self._pause_event.is_set():
                                if self._state != "paused":
                                    self._state = "paused"
                                    self._emit("state", "paused")
                                time.sleep(0.04)
                                continue
                            if self._state == "paused":
                                self._state = "playing"
                                self._emit("state", "playing")

                            block = wav[cursor : cursor + BLOCK_FRAMES]
                            scaled = np.clip(block * self._volume, -1.0, 1.0).astype(np.float32)
                            stream.write(scaled.reshape(-1, 1))
                            cursor += BLOCK_FRAMES

                        if restarted or self._stop_event.is_set():
                            break
                        idx += 1
                except Exception as exc:
                    self._emit("error", f"Audio playback error: {exc}")
                    break
                finally:
                    gen_stop.set()
                    if stream is not None:
                        try:
                            stream.stop()
                            stream.close()
                        except Exception:
                            pass
                    prod_thread.join(timeout=0.5)

                if not restarted:
                    break

            self._state = "stopped"
            self._pause_event.clear()
            self._emit("done")
            self._emit("state", "stopped")

        self._play_thread = threading.Thread(target=worker, daemon=True)
        self._play_thread.start()

    def pause(self) -> None:
        if self._state == "playing":
            self._pause_event.set()
            self._state = "paused"
            self._emit("state", "paused")

    def resume(self) -> None:
        if self._state == "paused":
            self._pause_event.clear()
            self._state = "playing"
            self._emit("state", "playing")

    def toggle_pause(self) -> None:
        if self._state == "playing":
            self.pause()
        elif self._state == "paused":
            self.resume()

    def skip(self, delta: int) -> None:
        if self._state in ("playing", "paused", "loading"):
            with self._skip_lock:
                self._skip_delta += delta

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.clear()
        if self._play_thread and self._play_thread.is_alive():
            self._play_thread.join(timeout=1.5)
        self._play_thread = None
        self._state = "stopped"

    def export_to_file(
        self,
        segments: list[SpeechSegment],
        output_path: str,
        voice_id: str,
        speed: float,
        pitch_semitones: float,
        volume: float,
        tier: str = "fp32",
        progress_cb: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """Render all segments offline and save natively as MP3, WAV, FLAC, or OGG."""
        if not segments:
            raise ValueError("No speakable text found to export.")

        self.ensure_loaded(tier)
        ext = os.path.splitext(output_path)[1].lower()
        vol = float(np.clip(volume, 0.0, 1.5))

        chunks: list[np.ndarray] = []
        pause_pad = np.zeros(int(SAMPLE_RATE * 0.16), dtype=np.float32)
        total = len(segments)

        for i, seg in enumerate(segments):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Audio export cancelled.")
            wav, _sr = self.synthesize_chunk(
                seg.spoken_text,
                voice_id=voice_id,
                speed=speed,
                pitch_semitones=pitch_semitones,
                tier=tier,
            )
            chunks.append(np.clip(wav * vol, -1.0, 1.0).astype(np.float32))
            if i < total - 1:
                chunks.append(pause_pad)
            if progress_cb is not None:
                progress_cb(i + 1, total)

        audio = np.concatenate(chunks)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        if ext == ".mp3":
            # Prefer native libsndfile MP3 encoder (zero external binary needed)
            try:
                sf.write(
                    output_path,
                    audio,
                    SAMPLE_RATE,
                    format="MP3",
                    subtype="MPEG_LAYER_III",
                )
                return output_path
            except Exception:
                pass

            ffmpeg_bin = find_ffmpeg()
            if not ffmpeg_bin:
                raise RuntimeError(
                    "MP3 encoding is unavailable on this system. Please export as WAV instead."
                )
            tmp_wav = output_path + ".tmp.wav"
            try:
                sf.write(tmp_wav, audio, SAMPLE_RATE, subtype="PCM_16")
                proc = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-i",
                        tmp_wav,
                        "-codec:a",
                        "libmp3lame",
                        "-qscale:a",
                        "2",
                        output_path,
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode != 0:
                    raise RuntimeError(proc.stderr.decode("utf-8", errors="replace")[:400])
            finally:
                if os.path.exists(tmp_wav):
                    try:
                        os.remove(tmp_wav)
                    except OSError:
                        pass
        else:
            sf.write(output_path, audio, SAMPLE_RATE)

        return output_path
