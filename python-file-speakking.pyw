import os
import sys

# ─── Cross-Platform Self-Contained Venv Bootstrapper ─────────────────────────
if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _RES_DIR = getattr(sys, "_MEIPASS", _BASE_DIR)
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _RES_DIR = _BASE_DIR

_VENV_DIR = os.path.join(_BASE_DIR, ".venv")
_IS_TEST = "--test" in sys.argv

if os.name == "nt":
    _VENV_PY = os.path.join(
        _VENV_DIR,
        "Scripts",
        "python.exe" if (_IS_TEST or sys.executable.lower().endswith("python.exe")) else "pythonw.exe",
    )
else:
    _VENV_PY = os.path.join(_VENV_DIR, "bin", "python3")
    if not os.path.exists(_VENV_PY):
        _VENV_PY = os.path.join(_VENV_DIR, "bin", "python")

if (
    not getattr(sys, "frozen", False)
    and os.path.exists(_VENV_PY)
    and os.path.normcase(os.path.abspath(sys.prefix)) != os.path.normcase(os.path.abspath(_VENV_DIR))
):
    import subprocess

    subprocess.Popen([_VENV_PY, os.path.abspath(__file__), *sys.argv[1:]], cwd=_BASE_DIR)
    sys.exit(0)

# Enable crisp DPI rendering on high-DPI Windows displays
if sys.platform == "win32":
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

import json
import queue
import re
import shutil
import threading
import webbrowser
import tkinter as tk
import tkinter.filedialog as fd
import tkinter.messagebox as mb
import tkinter.ttk as ttk

from tts_engine import (
    TTSEngine,
    load_lexicon,
    save_lexicon,
    segment_text,
    supports_mp3_export,
)

APP_NAME = "SpeakKing"
APP_VERSION = "1.0.0"


def _resolve_resource_dir(name: str) -> str:
    candidates = [
        os.path.join(_BASE_DIR, name),
        os.path.join(_RES_DIR, name),
    ]
    for path in candidates:
        if os.path.isdir(path):
            return path
    return candidates[0]


def _resolve_writable_data_dir(bundled_data_dir: str) -> str:
    """Use local Data/ if writable; otherwise fall back to OS user config directory."""
    local_data = os.path.join(_BASE_DIR, "Data")
    try:
        os.makedirs(local_data, exist_ok=True)
        probe = os.path.join(local_data, ".write_test")
        with open(probe, "w", encoding="utf-8") as fp:
            fp.write("ok")
        os.remove(probe)
        target_dir = local_data
    except Exception:
        if sys.platform == "win32":
            root = os.environ.get("APPDATA") or os.path.expanduser("~")
            target_dir = os.path.join(root, "SpeakKing", "Data")
        elif sys.platform == "darwin":
            target_dir = os.path.expanduser("~/Library/Application Support/SpeakKing/Data")
        else:
            root = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
            target_dir = os.path.join(root, "SpeakKing", "Data")
        os.makedirs(target_dir, exist_ok=True)

    # Seed defaults from bundled Data/ if user data files are missing
    if os.path.isdir(bundled_data_dir) and os.path.abspath(bundled_data_dir) != os.path.abspath(target_dir):
        for fname in ("settings.json", "lexicon.json", "welcome_sample.md"):
            src = os.path.join(bundled_data_dir, fname)
            dst = os.path.join(target_dir, fname)
            if os.path.isfile(src) and not os.path.exists(dst):
                try:
                    shutil.copy2(src, dst)
                except Exception:
                    pass
    return target_dir


_BUNDLED_DATA_DIR = _resolve_resource_dir("Data")
DATA_DIR = _resolve_writable_data_dir(_BUNDLED_DATA_DIR)
MODELS_DIR = _resolve_resource_dir("models")
ASSETS_DIR = _resolve_resource_dir("assets")
SAMPLES_DIR = (
    os.path.join(_BUNDLED_DATA_DIR, "samples")
    if os.path.isdir(os.path.join(_BUNDLED_DATA_DIR, "samples"))
    else os.path.join(DATA_DIR, "samples")
)
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
SAMPLE_PATH = os.path.join(SAMPLES_DIR, "01_Welcome_to_SpeakKing.md")
if not os.path.isfile(SAMPLE_PATH):
    SAMPLE_PATH = os.path.join(DATA_DIR, "welcome_sample.md")

LIQUID_FEED_DIR = r"G:\antigravity\Liquid_Feed_Manuscript"

EDITOR_FONT_FAMILY = (
    "Segoe UI"
    if sys.platform == "win32"
    else ("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")
)

# ─── PasteKing Theme System ──────────────────────────────────────────────────
THEMES = {
    "Light": {
        "bg": "ivory2",
        "panel": "#DCDCDC",
        "text": "#222222",
        "muted": "#666666",
        "entry_bg": "#FFFFFF",
        "entry_fg": "#111111",
        "text_bg": "#FFFFFF",
        "text_fg": "#111111",
        "disabled_bg": "#E8E8E8",
        "button_bg": "#D3D3D3",
        "button_fg": "#111111",
        "top_on": "#50C878",
        "top_off": "#D3D3D3",
        "separator": "#BBBBBB",
        "speak_hl_bg": "#FFF1A8",
        "speak_hl_fg": "#111111",
    },
    "Dark": {
        "bg": "#1E1E1E",
        "panel": "#252526",
        "text": "#FFFFFF",
        "muted": "#C0CDCE",
        "entry_bg": "#2A2A2A",
        "entry_fg": "#FFFFFF",
        "text_bg": "#2A2A2A",
        "text_fg": "#FFFFFF",
        "disabled_bg": "#333338",
        "button_bg": "#3C4C85",
        "button_fg": "#FFFFFF",
        "top_on": "#DAB71F",
        "top_off": "#3C4C85",
        "separator": "#C0CDCE",
        "speak_hl_bg": "#485E26",
        "speak_hl_fg": "#FFFFFF",
    },
}

DEFAULT_SETTINGS = {
    "theme": "Light",
    "voice": "bm_george",
    "pitch": 0.0,
    "speed": 1.0,
    "volume": 1.0,
    "model_tier": "fp32",
    "clean_markdown": True,
    "monitor_clipboard": True,
    "font_size": 11,
    "show_properties": True,
    "custom_voices": {},
}

CURRENT_THEME_MODE = "Light"
CURRENT_THEME = THEMES["Light"]
COL_BG = CURRENT_THEME["bg"]
COL_A = "#90EE90"
COL_B = "#ADD8E6"
COL_C = "#FFB6C1"
COL_FOLDER = "#FFD700"
COL_HOME = "#F08080"
COL_BACK = "#D3D3D3"
COL_TOP_ON = "#50C878"
COL_TOP_OFF = "#D3D3D3"
COL_EDIT = "#DCDCDC"
COL_UP = "#E4E4E4"
COL_NEW = "#BEBEBE"


def apply_theme_globals(mode: str) -> None:
    global CURRENT_THEME_MODE, CURRENT_THEME
    global COL_BG, COL_A, COL_B, COL_C, COL_FOLDER, COL_HOME, COL_BACK
    global COL_TOP_ON, COL_TOP_OFF, COL_EDIT, COL_UP, COL_NEW

    mode = "Dark" if str(mode).lower() == "dark" else "Light"
    CURRENT_THEME_MODE = mode
    CURRENT_THEME = THEMES[mode]
    COL_BG = CURRENT_THEME["bg"]

    if mode == "Dark":
        COL_A = "#789044"
        COL_B = "#3C4C85"
        COL_C = "#964444"
        COL_FOLDER = "#B08F1A"
        COL_HOME = "#F08080"
        COL_BACK = "#4E5D9A"
        COL_TOP_ON = CURRENT_THEME["top_on"]
        COL_TOP_OFF = CURRENT_THEME["top_off"]
        COL_EDIT = "#3C4C85"
        COL_UP = "#5F6A6C"
        COL_NEW = "#789044"
    else:
        COL_A = "#90EE90"
        COL_B = "#ADD8E6"
        COL_C = "#FFB6C1"
        COL_FOLDER = "#FFD700"
        COL_HOME = "#F08080"
        COL_BACK = "#D3D3D3"
        COL_TOP_ON = "#50C878"
        COL_TOP_OFF = "#D3D3D3"
        COL_EDIT = "#DCDCDC"
        COL_UP = "#E4E4E4"
        COL_NEW = "#BEBEBE"


def load_settings() -> dict:
    os.makedirs(DATA_DIR, exist_ok=True)
    merged = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as fp:
                loaded = json.load(fp)
            if isinstance(loaded, dict):
                merged.update(loaded)
        except Exception:
            pass
    else:
        save_settings(merged)
    return merged


def save_settings(settings: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as fp:
        json.dump(settings, fp, indent=2, ensure_ascii=False)


# ─── Scrollable Frame (from PasteKing) ───────────────────────────────────────
class ScrollableFrame(tk.Frame):
    def __init__(self, parent, bg=COL_BG, **kwargs):
        tk.Frame.__init__(self, parent, bg=bg, **kwargs)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.inner.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfig(self._win_id, width=e.width),
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self._bind_scroll(self.inner)

    def _bind_scroll(self, w):
        w.bind("<MouseWheel>", self._scroll)
        w.bind("<Button-4>", self._scroll)
        w.bind("<Button-5>", self._scroll)

    def _scroll(self, event):
        if self.canvas.yview() == (0.0, 1.0):
            return
        if event.num == 4:
            self.canvas.yview_scroll(-1, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(1, "units")
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def add_widget(self, w):
        self._bind_scroll(w)

    def refresh_theme(self):
        self.configure(bg=COL_BG)
        self.canvas.configure(bg=COL_BG, highlightthickness=0, bd=0)
        self.inner.configure(bg=COL_BG)
        self.scrollbar.configure(
            bg=COL_BG,
            troughcolor=COL_BG,
            activebackground=COL_NEW,
            highlightthickness=0,
            bd=0,
        )
        try:
            self.canvas.itemconfig(self._win_id, width=self.canvas.winfo_width())
        except tk.TclError:
            pass


# ─── Top Toolbar (Speakonia Transport + PasteKing Right Controls) ────────────
class TopToolbar(tk.Frame):
    def __init__(self, parent, controller):
        tk.Frame.__init__(self, parent, bg=CURRENT_THEME["panel"])
        self.controller = controller
        self.on_top = False
        self.on_credits = False

        self.left_group = tk.Frame(self, bg=CURRENT_THEME["panel"])
        self.left_group.pack(side="left", padx=6, pady=4)

        self.right_group = tk.Frame(self, bg=CURRENT_THEME["panel"])
        self.right_group.pack(side="right", padx=6, pady=4)

        def mk_btn(group, text, cmd, col_key, padx=7):
            b = tk.Button(
                group,
                text=text,
                command=cmd,
                relief="flat",
                font=("Arial", 9),
                padx=padx,
                pady=3,
            )
            b._col_key = col_key
            b.pack(side="left", padx=2)
            return b

        self.new_btn = mk_btn(self.left_group, "📄 New", controller.new_document, "COL_EDIT")
        self.open_btn = mk_btn(self.left_group, "📂 Open", controller.open_file, "COL_EDIT")
        self.save_btn = mk_btn(self.left_group, "💾 Save", controller.save_file, "COL_EDIT")
        self.export_btn = mk_btn(self.left_group, "🔊 Save Audio", controller.open_export_dialog, "COL_B")

        self.sep1 = tk.Frame(self.left_group, width=2, height=22, bg=CURRENT_THEME["separator"])
        self.sep1.pack(side="left", padx=6, pady=2)

        self.play_btn = mk_btn(self.left_group, "▶ Play", controller.play_from_cursor, "COL_A", padx=9)
        self.pause_btn = mk_btn(self.left_group, "⏸ Pause", controller.toggle_pause, "COL_FOLDER")
        self.stop_btn = mk_btn(self.left_group, "⏹ Stop", controller.stop_speech, "COL_C")

        self.sep2 = tk.Frame(self.left_group, width=2, height=22, bg=CURRENT_THEME["separator"])
        self.sep2.pack(side="left", padx=6, pady=2)

        self.props_btn = mk_btn(
            self.left_group, "🎛 Properties", controller.toggle_properties_panel, "PROPS_ON"
        )
        self.autocopy_btn = mk_btn(
            self.left_group, "📋 Auto-Copy: ON", controller.toggle_clipboard_button, "CLIP_ON"
        )

        # PasteKing-style right controls
        self.credits_btn = tk.Button(
            self.right_group,
            text="📜 Credits",
            command=self.toggle_credits,
            bg=COL_TOP_OFF,
            fg=CURRENT_THEME["text"],
            font=("Arial", 8),
            relief="flat",
            padx=7,
            pady=3,
            activebackground=COL_TOP_ON,
        )
        self.credits_btn.pack(side="left", padx=2)

        self.theme_btn = tk.Button(
            self.right_group,
            text=self._theme_label(),
            command=controller.toggle_theme,
            bg=COL_TOP_OFF,
            fg=CURRENT_THEME["text"],
            font=("Arial", 8),
            relief="flat",
            padx=7,
            pady=3,
            activebackground=COL_TOP_ON,
        )
        self.theme_btn.pack(side="left", padx=2)

        self.pin_btn = tk.Button(
            self.right_group,
            text="📌 Pin",
            command=self.toggle_top,
            bg=COL_TOP_OFF,
            fg=CURRENT_THEME["text"],
            font=("Arial", 8),
            relief="flat",
            padx=7,
            pady=3,
            activebackground=COL_TOP_ON,
        )
        self.pin_btn.pack(side="left", padx=2)

        self.refresh_theme()

    def _theme_label(self) -> str:
        return "☀ Light" if CURRENT_THEME_MODE == "Dark" else "🌙 Dark"

    def _color_for_key(self, key: str) -> str:
        mapping = {
            "COL_A": COL_A,
            "COL_B": COL_B,
            "COL_C": COL_C,
            "COL_FOLDER": COL_FOLDER,
            "COL_EDIT": COL_EDIT,
            "PROPS_ON": COL_TOP_ON if self.controller.props_visible else COL_TOP_OFF,
            "CLIP_ON": COL_TOP_ON if self.controller.monitor_clip_var.get() else COL_TOP_OFF,
        }
        return mapping.get(key, COL_EDIT)

    def refresh_theme(self) -> None:
        panel_bg = CURRENT_THEME["panel"]
        self.configure(bg=panel_bg)
        self.left_group.configure(bg=panel_bg)
        self.right_group.configure(bg=panel_bg)
        self.sep1.configure(bg=CURRENT_THEME["separator"])
        self.sep2.configure(bg=CURRENT_THEME["separator"])

        clip_on = self.controller.monitor_clip_var.get()
        self.autocopy_btn.config(text="📋 Auto-Copy: ON" if clip_on else "📋 Auto-Copy: OFF")

        for btn in (
            self.new_btn,
            self.open_btn,
            self.save_btn,
            self.export_btn,
            self.play_btn,
            self.pause_btn,
            self.stop_btn,
            self.props_btn,
            self.autocopy_btn,
        ):
            col = self._color_for_key(btn._col_key)
            btn.config(bg=col, fg=CURRENT_THEME["text"], activebackground=col)

        credits_bg = COL_TOP_ON if self.on_credits else COL_TOP_OFF
        self.credits_btn.config(
            text="☰ Reader" if self.on_credits else "📜 Credits",
            bg=credits_bg,
            fg=CURRENT_THEME["text"],
            activebackground=COL_TOP_ON,
        )
        self.theme_btn.config(
            text=self._theme_label(),
            bg=COL_TOP_OFF,
            fg=CURRENT_THEME["text"],
            activebackground=COL_TOP_ON,
        )
        pin_bg = COL_TOP_ON if self.on_top else COL_TOP_OFF
        self.pin_btn.config(
            text="📌 Pinned!" if self.on_top else "📌 Pin",
            bg=pin_bg,
            fg=CURRENT_THEME["text"],
            activebackground=COL_TOP_ON,
        )

    def update_playback_state(self, state: str) -> None:
        if state == "paused":
            self.pause_btn.config(text="▶ Resume")
        else:
            self.pause_btn.config(text="⏸ Pause")

    def toggle_top(self) -> None:
        self.on_top = not self.on_top
        self.controller.wm_attributes("-topmost", self.on_top)
        self.refresh_theme()

    def toggle_credits(self) -> None:
        self.on_credits = not self.on_credits
        if self.on_credits:
            self.controller.show_credits()
        else:
            self.controller.show_reader()
        self.refresh_theme()

    def set_credits_off(self) -> None:
        self.on_credits = False
        self.refresh_theme()


# ─── Speech Properties Sidebar (Speakonia Layout) ────────────────────────────
class SpeechPropertiesPanel(tk.Frame):
    def __init__(self, parent, controller):
        tk.Frame.__init__(self, parent, bg=CURRENT_THEME["panel"], bd=1, relief="solid")
        self.controller = controller
        self._voices: list[tuple[str, str, str]] = []

        self.hdr_bar = tk.Frame(self, bg=CURRENT_THEME["panel"])
        self.hdr_bar.pack(fill="x", padx=8, pady=(6, 2))

        self.close_btn = tk.Button(
            self.hdr_bar,
            text="✕",
            command=controller.toggle_properties_panel,
            relief="flat",
            font=("Arial", 8, "bold"),
            padx=5,
            pady=1,
        )
        self.close_btn.pack(side="left")

        self.help_btn = tk.Button(
            self.hdr_bar,
            text="?",
            command=self._show_quick_help,
            relief="flat",
            font=("Arial", 8, "bold"),
            padx=6,
            pady=1,
        )
        self.help_btn.pack(side="right")

        self.title_lbl = tk.Label(
            self,
            text="Speech Properties",
            font=("Arial", 11, "bold"),
            anchor="w",
            justify="left",
        )
        self.title_lbl.pack(fill="x", padx=12, pady=(4, 10))

        self.voice_lbl = tk.Label(self, text="Voice", font=("Arial", 9, "bold"), anchor="w")
        self.voice_lbl.pack(fill="x", padx=12, pady=(2, 2))

        self.voice_var = tk.StringVar()
        self.voice_combo = ttk.Combobox(
            self, textvariable=self.voice_var, state="readonly", font=("Arial", 9)
        )
        self.voice_combo.pack(fill="x", padx=12, pady=(0, 10))

        self.tier_lbl = tk.Label(self, text="Neural Model", font=("Arial", 9, "bold"), anchor="w")
        self.tier_lbl.pack(fill="x", padx=12, pady=(2, 2))
        self.tier_frame = tk.Frame(self)
        self.tier_frame.pack(fill="x", padx=12, pady=(0, 10))
        self.tier_var = tk.StringVar(value=controller.settings.get("model_tier", "fp32"))

        self.fp32_btn = tk.Button(
            self.tier_frame,
            text="Studio FP32",
            command=lambda: self._select_tier("fp32"),
            relief="flat",
            font=("Arial", 8, "bold"),
            pady=4,
        )
        self.fp32_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))

        self.int8_btn = tk.Button(
            self.tier_frame,
            text="Turbo INT8",
            command=lambda: self._select_tier("int8"),
            relief="flat",
            font=("Arial", 8, "bold"),
            pady=4,
        )
        self.int8_btn.pack(side="left", fill="x", expand=True, padx=(3, 0))

        self.pitch_row = tk.Frame(self)
        self.pitch_row.pack(fill="x", padx=12, pady=(2, 0))
        self.pitch_lbl = tk.Label(self.pitch_row, text="Pitch", font=("Arial", 9, "bold"), anchor="w")
        self.pitch_lbl.pack(side="left")
        self.pitch_val_lbl = tk.Label(self.pitch_row, text="0.0 st", font=("Arial", 8), anchor="e")
        self.pitch_val_lbl.pack(side="right")

        self.pitch_var = tk.DoubleVar(value=float(controller.settings.get("pitch", 0.0)))
        self.pitch_scale = tk.Scale(
            self,
            from_=-6.0,
            to=6.0,
            resolution=0.5,
            orient="horizontal",
            variable=self.pitch_var,
            showvalue=False,
            command=lambda _v: self._update_slider_labels(),
            highlightthickness=0,
            bd=0,
        )
        self.pitch_scale.pack(fill="x", padx=10, pady=(0, 8))

        self.speed_row = tk.Frame(self)
        self.speed_row.pack(fill="x", padx=12, pady=(2, 0))
        self.speed_lbl = tk.Label(self.speed_row, text="Speed", font=("Arial", 9, "bold"), anchor="w")
        self.speed_lbl.pack(side="left")
        self.speed_val_lbl = tk.Label(self.speed_row, text="1.00x", font=("Arial", 8), anchor="e")
        self.speed_val_lbl.pack(side="right")

        self.speed_var = tk.DoubleVar(value=float(controller.settings.get("speed", 1.0)))
        self.speed_scale = tk.Scale(
            self,
            from_=0.50,
            to=2.00,
            resolution=0.05,
            orient="horizontal",
            variable=self.speed_var,
            showvalue=False,
            command=lambda _v: self._update_slider_labels(),
            highlightthickness=0,
            bd=0,
        )
        self.speed_scale.pack(fill="x", padx=10, pady=(0, 8))

        self.vol_row = tk.Frame(self)
        self.vol_row.pack(fill="x", padx=12, pady=(2, 0))
        self.vol_lbl = tk.Label(self.vol_row, text="Volume", font=("Arial", 9, "bold"), anchor="w")
        self.vol_lbl.pack(side="left")
        self.vol_val_lbl = tk.Label(self.vol_row, text="100%", font=("Arial", 8), anchor="e")
        self.vol_val_lbl.pack(side="right")

        self.vol_var = tk.IntVar(value=int(round(float(controller.settings.get("volume", 1.0)) * 100)))
        self.vol_scale = tk.Scale(
            self,
            from_=0,
            to=150,
            resolution=5,
            orient="horizontal",
            variable=self.vol_var,
            showvalue=False,
            command=lambda _v: self._on_volume_slide(),
            highlightthickness=0,
            bd=0,
        )
        self.vol_scale.pack(fill="x", padx=10, pady=(0, 12))

        self.btn_row1 = tk.Frame(self)
        self.btn_row1.pack(fill="x", padx=12, pady=(2, 6))
        self.apply_btn = tk.Button(
            self.btn_row1,
            text="Apply",
            command=controller.apply_properties,
            relief="flat",
            font=("Arial", 9, "bold"),
            pady=5,
        )
        self.apply_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.reset_btn = tk.Button(
            self.btn_row1,
            text="Reset",
            command=controller.reset_properties,
            relief="flat",
            font=("Arial", 9),
            pady=5,
        )
        self.reset_btn.pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.test_btn = tk.Button(
            self,
            text="Test",
            command=controller.test_voice,
            relief="flat",
            font=("Arial", 9, "bold"),
            pady=5,
        )
        self.test_btn.pack(fill="x", padx=12, pady=(0, 12))

        self.btn_row2 = tk.Frame(self)
        self.btn_row2.pack(fill="x", padx=12, pady=(0, 8))
        self.about_btn = tk.Button(
            self.btn_row2,
            text="About...",
            command=controller.show_about_dialog,
            relief="flat",
            font=("Arial", 9),
            pady=5,
        )
        self.about_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.lexicon_btn = tk.Button(
            self.btn_row2,
            text="Lexicon...",
            command=controller.open_lexicon_dialog,
            relief="flat",
            font=("Arial", 9),
            pady=5,
        )
        self.lexicon_btn.pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.blend_btn = tk.Button(
            self,
            text="🎛 Voice Blender...",
            command=controller.open_blender_dialog,
            relief="flat",
            font=("Arial", 8),
            pady=4,
        )
        self.blend_btn.pack(fill="x", padx=12, pady=(0, 12))

        self._update_slider_labels()
        self.refresh_theme()

    def _select_tier(self, tier: str) -> None:
        self.tier_var.set(tier)
        self.refresh_theme()

    def _on_volume_slide(self) -> None:
        self._update_slider_labels()
        self.controller.engine.set_volume(self.vol_var.get() / 100.0)

    def _update_slider_labels(self) -> None:
        self.pitch_val_lbl.config(text=f"{self.pitch_var.get():+.1f} st")
        self.speed_val_lbl.config(text=f"{self.speed_var.get():.2f}x")
        self.vol_val_lbl.config(text=f"{self.vol_var.get()}%")

    def populate_voices(self, voices: list[tuple[str, str, str]], selected_id: str) -> None:
        self._voices = voices
        labels = [label for _vid, label, _lang in voices]
        self.voice_combo["values"] = labels
        idx = 0
        for i, (vid, _lbl, _lang) in enumerate(voices):
            if vid == selected_id:
                idx = i
                break
        if labels:
            self.voice_combo.current(idx)

    def get_selected_voice_id(self) -> str:
        idx = self.voice_combo.current()
        if 0 <= idx < len(self._voices):
            return self._voices[idx][0]
        return self.controller.settings.get("voice", "bm_george")

    def _show_quick_help(self) -> None:
        mb.showinfo(
            "Speech Properties Help",
            "• Voice: Choose from 54 offline Kokoro-82M neural voices (British English listed first) or custom Voice Blends.\n"
            "• Neural Model: Studio FP32 delivers highest clarity; Turbo INT8 reduces memory footprint.\n"
            "• Pitch & Speed: Adjust vocal tone (-6 to +6 semitones) independently from reading tempo (0.50x to 2.00x).\n"
            "• Volume: Adjusts speaker output live even mid-sentence.\n"
            "• Apply / Test: Click Apply to save and apply changes, or Test to hear a quick sample.\n"
            "• Lexicon...: Teach SpeakKing custom pronunciations for brand names and acronyms.",
            parent=self.controller,
        )

    def refresh_theme(self) -> None:
        pbg = CURRENT_THEME["panel"]
        tfg = CURRENT_THEME["text"]
        mfg = CURRENT_THEME["muted"]
        self.configure(bg=pbg)

        for frame in (
            self.hdr_bar,
            self.tier_frame,
            self.pitch_row,
            self.speed_row,
            self.vol_row,
            self.btn_row1,
            self.btn_row2,
        ):
            frame.configure(bg=pbg)

        for lbl in (
            self.title_lbl,
            self.voice_lbl,
            self.tier_lbl,
            self.pitch_lbl,
            self.speed_lbl,
            self.vol_lbl,
        ):
            lbl.configure(bg=pbg, fg=tfg)

        for val_lbl in (self.pitch_val_lbl, self.speed_val_lbl, self.vol_val_lbl):
            val_lbl.configure(bg=pbg, fg=mfg)

        for sc in (self.pitch_scale, self.speed_scale, self.vol_scale):
            sc.configure(
                bg=pbg,
                fg=tfg,
                troughcolor=CURRENT_THEME["entry_bg"],
                activebackground=COL_B,
            )

        tier = self.tier_var.get()
        self.fp32_btn.configure(
            bg=COL_TOP_ON if tier == "fp32" else COL_TOP_OFF,
            fg=tfg,
            relief="solid" if tier == "fp32" else "flat",
            bd=1 if tier == "fp32" else 0,
        )
        self.int8_btn.configure(
            bg=COL_TOP_ON if tier == "int8" else COL_TOP_OFF,
            fg=tfg,
            relief="solid" if tier == "int8" else "flat",
            bd=1 if tier == "int8" else 0,
        )

        self.close_btn.configure(bg=COL_EDIT, fg=tfg, activebackground=COL_C)
        self.help_btn.configure(bg=COL_EDIT, fg=tfg, activebackground=COL_B)
        self.apply_btn.configure(bg=COL_A, fg=tfg, activebackground=COL_A)
        self.reset_btn.configure(bg=COL_BACK, fg=tfg, activebackground=COL_BACK)
        self.test_btn.configure(bg=COL_B, fg=tfg, activebackground=COL_B)
        self.about_btn.configure(bg=COL_EDIT, fg=tfg, activebackground=COL_EDIT)
        self.lexicon_btn.configure(bg=COL_FOLDER, fg=tfg, activebackground=COL_FOLDER)
        self.blend_btn.configure(bg=COL_EDIT, fg=tfg, activebackground=COL_B)


# ─── Credits & Settings Page (Centred Body + Antigravity & PasteKing Credits) ─
class CreditsPage(tk.Frame):
    def __init__(self, parent, controller):
        tk.Frame.__init__(self, parent, bg=COL_BG)
        self.controller = controller
        self.sf = ScrollableFrame(self, bg=COL_BG)
        self.sf.pack(fill="both", expand=True)
        inner = self.sf.inner

        def heading(text, pady=(14, 4)):
            w = tk.Label(
                inner,
                text=text,
                bg=COL_BG,
                fg=CURRENT_THEME["text"],
                wraplength=680,
                justify="center",
                anchor="center",
                font=("Arial", 11, "bold"),
            )
            w.pack(padx=20, pady=pady, fill="x")
            self.sf.add_widget(w)

        def body(text, pady=(3, 3), font_size=9, italic=False):
            font_style = ("Arial", font_size, "italic" if italic else "normal")
            w = tk.Label(
                inner,
                text=text,
                bg=COL_BG,
                fg=CURRENT_THEME["text"],
                wraplength=680,
                justify="center",
                anchor="center",
                font=font_style,
            )
            w.pack(padx=28, pady=pady, fill="x")
            self.sf.add_widget(w)

        def link(label, url, col_key):
            col = COL_A if col_key == "COL_A" else (COL_FOLDER if col_key == "COL_FOLDER" else COL_B)
            b = tk.Button(
                inner,
                text=label,
                command=lambda: webbrowser.open(url),
                bg=col,
                fg=CURRENT_THEME["text"],
                relief="flat",
                font=("Arial", 9),
                pady=5,
                activebackground=col,
            )
            b._col_key = col_key
            b.pack(padx=60, pady=4, fill="x")
            self.sf.add_widget(b)

        def div():
            d = tk.Label(
                inner,
                text="─" * 64,
                bg=COL_BG,
                fg=CURRENT_THEME["separator"],
                font=("Arial", 8),
                justify="center",
                anchor="center",
            )
            d.pack(pady=6, fill="x")
            self.sf.add_widget(d)

        # --- Header ---
        w_title = tk.Label(
            inner,
            text=f"🔊  {APP_NAME} v{APP_VERSION}",
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            justify="center",
            anchor="center",
            font=("Arial", 15, "bold"),
        )
        w_title.pack(padx=14, pady=(16, 2), fill="x")
        self.sf.add_widget(w_title)

        w_sub = tk.Label(
            inner,
            text="Created by David William Beck",
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            justify="center",
            anchor="center",
            font=("Arial", 10, "bold"),
        )
        w_sub.pack(padx=14, pady=(0, 2), fill="x")
        self.sf.add_widget(w_sub)

        w_co = tk.Label(
            inner,
            text="Co-Engineered with Antigravity (Google DeepMind)",
            bg=COL_BG,
            fg=CURRENT_THEME["muted"],
            justify="center",
            anchor="center",
            font=("Arial", 9, "italic"),
        )
        w_co.pack(padx=14, pady=(0, 6), fill="x")
        self.sf.add_widget(w_co)

        link("🌐  www.dwbeck.com", "https://www.dwbeck.com", "COL_B")
        div()

        # --- Offline Neural Engine ---
        heading("🧠  Offline Neural Engine (Kokoro-82M vs Whisper)")
        body(
            "SpeakKing runs 100% offline on your own hardware using Kokoro-82M via ONNX Runtime, paired with eSpeak-NG phonemisation and 54 neural voices across British English, American English, and international languages."
        )
        body(
            "A helpful technical note: OpenAI Whisper is a Speech-to-Text transcription model (turning audio into text), whereas Kokoro-82M is a dedicated open-weight Text-to-Speech model (turning text into expressive speech) with zero cloud fees, zero telemetry, and complete privacy."
        )
        div()

        # --- Quick Guide ---
        heading("📖  How to Use SpeakKing")
        body(
            "Paste or open any .txt, .md, or .html document, or pick a reading sample from the File menu. Press Play (F5) to speak from the cursor or selection, Pause (F6) to hold, and Stop (F7) to halt."
        )
        body(
            "Clipboard Auto-Read starts ON by default so copying any paragraph automatically reads it aloud. Click 'Auto-Copy: ON' on the toolbar anytime to toggle it, and your preference is saved automatically for future launches."
        )
        body(
            "Open Speech Properties on the right to choose a Voice, switch between Studio FP32 and Turbo INT8, and adjust Pitch, Speed, and live Volume. Click Save Audio (Ctrl+E) to export studio-quality WAV, FLAC, OGG, or MP3 files offline, or open Tools -> Lexicon... and Voice Blender... to customise pronunciation and voice styles."
        )
        div()

        # --- Support ---
        heading("💚  Support")
        body(
            "SpeakKing is free, open-source software. You are welcome to use, share, or modify it freely. If it helps you read books, drafts, or web pages more comfortably, a coffee is always appreciated!"
        )
        link("☕  Buy David a Coffee — PayPal", "https://www.paypal.me/dwbeck", "COL_A")
        div()

        # --- Companion Tool: PasteKing ---
        heading("👑  Companion Tool — PasteKing")
        body(
            "Also by David William Beck: meet PasteKing, the lightweight, always-on-top clipboard, links, and shortcut companion whose clean style and open-source spirit inspired SpeakKing."
        )
        link("👑  Visit PasteKing — dwbeck.com/blog/pasteking.html", "https://www.dwbeck.com/blog/pasteking.html", "COL_FOLDER")
        div()

        # --- Disclaimer ---
        heading("⚖️  Disclaimer")
        body(
            "This application is provided for use strictly at your own risk. The developers assume no legal responsibility or liability for any errors, accidental file overwrites, or issues arising from execution.",
            font_size=8,
        )
        body(
            "SpeakKing is built using Python, Tkinter, Kokoro-82M (Apache 2.0), kokoro-onnx (MIT), ONNX Runtime, sounddevice, soundfile, and NumPy. Everything runs locally offline without external tracking or telemetry.",
            font_size=8,
        )

        # --- Footer ---
        w_foot = tk.Label(
            inner,
            text="© David William Beck & Antigravity  —  Free & Open Source  🐍",
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            font=("Arial", 8),
            justify="center",
            anchor="center",
        )
        w_foot.pack(pady=(12, 18), fill="x")
        self.sf.add_widget(w_foot)

    def refresh_theme(self) -> None:
        self.configure(bg=COL_BG)
        self.sf.refresh_theme()
        for w in self.sf.inner.winfo_children():
            if isinstance(w, tk.Label):
                txt = w.cget("text")
                if txt.startswith("─"):
                    w.config(bg=COL_BG, fg=CURRENT_THEME["separator"])
                elif txt.startswith("Co-Engineered with"):
                    w.config(bg=COL_BG, fg=CURRENT_THEME["muted"])
                else:
                    w.config(bg=COL_BG, fg=CURRENT_THEME["text"])
            elif isinstance(w, tk.Button):
                col_key = getattr(w, "_col_key", "COL_B")
                col = COL_A if col_key == "COL_A" else (COL_FOLDER if col_key == "COL_FOLDER" else COL_B)
                w.config(bg=col, activebackground=col, fg=CURRENT_THEME["text"])


# ─── Dialogs: Lexicon, Voice Blender, Export, About ──────────────────────────
class LexiconDialog(tk.Toplevel):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.title("📖  Pronunciation Lexicon")
        self.configure(bg=COL_BG)
        self.minsize(560, 420)
        self.transient(parent)
        self.grab_set()

        self.entries = [dict(e) for e in controller.engine.lexicon]

        tk.Label(
            self,
            text="Teach SpeakKing how to pronounce acronyms, brand names, or technical terms:",
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            font=("Arial", 9),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 6))

        list_frame = tk.Frame(self, bg=COL_BG)
        list_frame.pack(fill="both", expand=True, padx=14, pady=4)

        self.listbox = tk.Listbox(
            list_frame,
            font=("Arial", 9),
            bg=CURRENT_THEME["entry_bg"],
            fg=CURRENT_THEME["entry_fg"],
            selectbackground=COL_B,
            selectforeground=CURRENT_THEME["text"],
            bd=1,
            relief="solid",
        )
        sb = tk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        form = tk.Frame(self, bg=COL_BG)
        form.pack(fill="x", padx=14, pady=8)

        tk.Label(form, text="Find:", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9, "bold")).grid(
            row=0, column=0, sticky="w", padx=(0, 6)
        )
        self.find_var = tk.StringVar()
        self.find_entry = tk.Entry(
            form,
            textvariable=self.find_var,
            font=("Arial", 9),
            bg=CURRENT_THEME["entry_bg"],
            fg=CURRENT_THEME["entry_fg"],
            insertbackground=CURRENT_THEME["entry_fg"],
            relief="solid",
            bd=1,
        )
        self.find_entry.grid(row=0, column=1, sticky="ew", padx=(0, 10))

        tk.Label(form, text="Speak As:", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9, "bold")).grid(
            row=0, column=2, sticky="w", padx=(0, 6)
        )
        self.rep_var = tk.StringVar()
        self.rep_entry = tk.Entry(
            form,
            textvariable=self.rep_var,
            font=("Arial", 9),
            bg=CURRENT_THEME["entry_bg"],
            fg=CURRENT_THEME["entry_fg"],
            insertbackground=CURRENT_THEME["entry_fg"],
            relief="solid",
            bd=1,
        )
        self.rep_entry.grid(row=0, column=3, sticky="ew")
        form.grid_columnconfigure(1, weight=1)
        form.grid_columnconfigure(3, weight=1)

        opts = tk.Frame(self, bg=COL_BG)
        opts.pack(fill="x", padx=14, pady=(0, 6))
        self.case_var = tk.BooleanVar(value=False)
        self.word_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            opts,
            text="Case-sensitive",
            variable=self.case_var,
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            selectcolor=CURRENT_THEME["entry_bg"],
            activebackground=COL_BG,
        ).pack(side="left", padx=(0, 14))
        tk.Checkbutton(
            opts,
            text="Whole word only",
            variable=self.word_var,
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            selectcolor=CURRENT_THEME["entry_bg"],
            activebackground=COL_BG,
        ).pack(side="left")

        btns = tk.Frame(self, bg=COL_BG)
        btns.pack(fill="x", padx=14, pady=(4, 14))
        tk.Button(
            btns,
            text="＋ Add / Update",
            command=self._add_or_update,
            bg=COL_A,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9, "bold"),
            padx=10,
            pady=5,
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            btns,
            text="🗑 Remove",
            command=self._remove_selected,
            bg=COL_C,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9),
            padx=10,
            pady=5,
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            btns,
            text="🔊 Test Phrase",
            command=self._test_phrase,
            bg=COL_B,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9),
            padx=10,
            pady=5,
        ).pack(side="left")
        tk.Button(
            btns,
            text="✓ Save & Close",
            command=self._save_close,
            bg=COL_FOLDER,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9, "bold"),
            padx=12,
            pady=5,
        ).pack(side="right")

        self._refresh_list()
        self._center_over_parent(parent)

    def _center_over_parent(self, parent):
        self.update_idletasks()
        x = parent.winfo_x() + max(20, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_y() + max(20, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{x}+{y}")

    def _refresh_list(self):
        self.listbox.delete(0, "end")
        for e in self.entries:
            flags = []
            if e.get("case_sensitive"):
                flags.append("Case")
            if e.get("whole_word", True):
                flags.append("Word")
            tag = f" [{'/'.join(flags)}]" if flags else ""
            self.listbox.insert("end", f"{e['find']}  ->  {e['replace']}{tag}")

    def _on_select(self, _evt):
        sel = self.listbox.curselection()
        if not sel:
            return
        entry = self.entries[sel[0]]
        self.find_var.set(entry.get("find", ""))
        self.rep_var.set(entry.get("replace", ""))
        self.case_var.set(bool(entry.get("case_sensitive", False)))
        self.word_var.set(bool(entry.get("whole_word", True)))

    def _add_or_update(self):
        find_val = self.find_var.get().strip()
        rep_val = self.rep_var.get().strip()
        if not find_val:
            mb.showwarning("Lexicon", "Please enter a word or phrase in 'Find'.", parent=self)
            return
        item = {
            "find": find_val,
            "replace": rep_val,
            "case_sensitive": bool(self.case_var.get()),
            "whole_word": bool(self.word_var.get()),
        }
        for i, existing in enumerate(self.entries):
            if existing.get("find", "").lower() == find_val.lower():
                self.entries[i] = item
                break
        else:
            self.entries.append(item)
        self._refresh_list()

    def _remove_selected(self):
        sel = self.listbox.curselection()
        if sel:
            del self.entries[sel[0]]
            self._refresh_list()

    def _test_phrase(self):
        phrase = self.rep_var.get().strip() or self.find_var.get().strip()
        if phrase:
            self.controller.speak_quick_text(phrase)

    def _save_close(self):
        save_lexicon(self.controller.engine.lexicon_path, self.entries)
        self.controller.engine.reload_lexicon()
        self.controller.set_status("Pronunciation Lexicon saved.")
        self.destroy()


class VoiceBlenderDialog(tk.Toplevel):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.title("🎛  Neural Voice Blender")
        self.configure(bg=COL_BG)
        self.minsize(460, 320)
        self.transient(parent)
        self.grab_set()

        base_voices = [
            (vid, lbl)
            for vid, lbl, _lang in controller.available_voices
            if not vid.startswith("blend_")
        ]
        self._base_voices = base_voices
        labels = [lbl for _vid, lbl in base_voices]

        tk.Label(
            self,
            text="Mix two Kokoro-82M voice embeddings into a custom voice preset:",
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            font=("Arial", 9),
            anchor="w",
        ).pack(fill="x", padx=14, pady=(12, 8))

        tk.Label(self, text="Preset Name:", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9, "bold")).pack(
            anchor="w", padx=14
        )
        self.name_var = tk.StringVar(value="Warm British Narrator")
        tk.Entry(
            self,
            textvariable=self.name_var,
            font=("Arial", 9),
            bg=CURRENT_THEME["entry_bg"],
            fg=CURRENT_THEME["entry_fg"],
            relief="solid",
            bd=1,
        ).pack(fill="x", padx=14, pady=(2, 8))

        tk.Label(self, text="Voice A:", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9, "bold")).pack(
            anchor="w", padx=14
        )
        self.va_combo = ttk.Combobox(self, values=labels, state="readonly", font=("Arial", 9))
        self.va_combo.pack(fill="x", padx=14, pady=(2, 8))
        if labels:
            self.va_combo.current(0)

        tk.Label(self, text="Voice B:", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9, "bold")).pack(
            anchor="w", padx=14
        )
        self.vb_combo = ttk.Combobox(self, values=labels, state="readonly", font=("Arial", 9))
        self.vb_combo.pack(fill="x", padx=14, pady=(2, 8))
        if len(labels) > 4:
            self.vb_combo.current(4)
        elif labels:
            self.vb_combo.current(0)

        self.ratio_lbl = tk.Label(
            self, text="Mix Ratio: 60% Voice A / 40% Voice B", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9)
        )
        self.ratio_lbl.pack(anchor="w", padx=14)
        self.ratio_var = tk.IntVar(value=60)
        tk.Scale(
            self,
            from_=10,
            to=90,
            resolution=5,
            orient="horizontal",
            variable=self.ratio_var,
            showvalue=False,
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            troughcolor=CURRENT_THEME["entry_bg"],
            highlightthickness=0,
            command=lambda _v: self.ratio_lbl.config(
                text=f"Mix Ratio: {self.ratio_var.get()}% Voice A / {100 - self.ratio_var.get()}% Voice B"
            ),
        ).pack(fill="x", padx=12, pady=(0, 12))

        btns = tk.Frame(self, bg=COL_BG)
        btns.pack(fill="x", padx=14, pady=(0, 14))
        tk.Button(
            btns,
            text="✓ Save Blend & Select",
            command=self._save_blend,
            bg=COL_A,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9, "bold"),
            pady=5,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Button(
            btns,
            text="Cancel",
            command=self.destroy,
            bg=COL_BACK,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9),
            pady=5,
        ).pack(side="left", fill="x", expand=True)

        self.update_idletasks()
        x = parent.winfo_x() + max(20, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_y() + max(20, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{x}+{y}")

    def _save_blend(self):
        name = self.name_var.get().strip()
        if not name:
            mb.showwarning("Voice Blender", "Please enter a name for your blended voice.", parent=self)
            return
        va = self._base_voices[self.va_combo.current()][0]
        vb = self._base_voices[self.vb_combo.current()][0]
        weight_a = self.ratio_var.get() / 100.0
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "custom"
        blend_id = f"blend_{slug}"

        custom = self.controller.settings.setdefault("custom_voices", {})
        custom[blend_id] = {
            "label": name,
            "voice_a": va,
            "voice_b": vb,
            "weight_a": weight_a,
        }
        self.controller.settings["voice"] = blend_id
        save_settings(self.controller.settings)
        self.controller.engine.set_custom_voices(custom)
        self.controller.refresh_voice_list()
        self.controller.set_status(f"Saved blended voice: {name}")
        self.destroy()


class ExportProgressDialog(tk.Toplevel):
    def __init__(self, parent, title_text: str):
        super().__init__(parent)
        self.title(title_text)
        self.configure(bg=COL_BG)
        self.minsize(420, 150)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.cancel_event = threading.Event()
        self.status_lbl = tk.Label(
            self, text="Preparing offline synthesis...", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 9)
        )
        self.status_lbl.pack(fill="x", padx=16, pady=(16, 8))

        self.pbar = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.pbar.pack(fill="x", padx=16, pady=(0, 12))

        self.cancel_btn = tk.Button(
            self,
            text="Cancel",
            command=self._cancel,
            bg=COL_C,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9),
            padx=14,
            pady=4,
        )
        self.cancel_btn.pack(pady=(0, 14))

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.update_idletasks()
        x = parent.winfo_x() + max(20, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_y() + max(20, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{x}+{y}")

    def _cancel(self):
        self.cancel_event.set()
        self.status_lbl.config(text="Cancelling...")

    def set_progress(self, done: int, total: int, label: str | None = None):
        pct = int((done / total) * 100) if total > 0 else 0
        self.pbar["value"] = pct
        if label:
            self.status_lbl.config(text=label)
        else:
            self.status_lbl.config(text=f"Rendering chunk {done} of {total} ({pct}%)...")


class AboutDialog(tk.Toplevel):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.title(f"About {APP_NAME}")
        self.configure(bg=COL_BG)
        self.minsize(450, 340)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        tk.Label(
            self, text=f"🔊  {APP_NAME} v{APP_VERSION}", bg=COL_BG, fg=CURRENT_THEME["text"], font=("Arial", 14, "bold")
        ).pack(pady=(16, 2))
        tk.Label(
            self,
            text="Offline Neural Text-to-Speech Reader",
            bg=COL_BG,
            fg=CURRENT_THEME["muted"],
            font=("Arial", 9, "italic"),
        ).pack(pady=(0, 10))

        info = (
            "Created by David William Beck\n"
            "Co-Engineered with Antigravity (Google DeepMind)\n"
            "Styled after PasteKing · Inspired by classic Speakonia\n\n"
            "Engine: Kokoro-82M (kokoro-onnx) · 54 Offline Neural Voices\n"
            "Privacy: 100% local inference, zero internet required\n\n"
            "Website: www.dwbeck.com\n"
            "PasteKing: www.dwbeck.com/blog/pasteking.html\n"
            "GitHub: github.com/WARTORIOUS/SpeakKing\n"
            "Support: paypal.me/dwbeck"
        )
        tk.Label(
            self,
            text=info,
            bg=COL_BG,
            fg=CURRENT_THEME["text"],
            font=("Arial", 9),
            justify="center",
        ).pack(padx=20, pady=6)

        bf = tk.Frame(self, bg=COL_BG)
        bf.pack(fill="x", padx=20, pady=(10, 16))
        tk.Button(
            bf,
            text="📜 Open Full Credits",
            command=lambda: (self.destroy(), controller.open_credits_tab()),
            bg=COL_B,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9),
            pady=5,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Button(
            bf,
            text="Close",
            command=self.destroy,
            bg=COL_A,
            fg=CURRENT_THEME["text"],
            relief="flat",
            font=("Arial", 9, "bold"),
            pady=5,
        ).pack(side="left", fill="x", expand=True)

        self.update_idletasks()
        x = parent.winfo_x() + max(20, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_y() + max(20, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{x}+{y}")


# ─── Main Application Controller ─────────────────────────────────────────────
class UI_Controller(tk.Tk):
    def __init__(self, initial_file: str | None = None):
        super().__init__()
        self.settings = load_settings()
        apply_theme_globals(self.settings.get("theme", "Light"))

        self.engine = TTSEngine(MODELS_DIR, DATA_DIR)
        self.engine.set_custom_voices(self.settings.get("custom_voices", {}))
        self.available_voices: list[tuple[str, str, str]] = []

        self.current_file: str | None = None
        self.props_visible = bool(self.settings.get("show_properties", True))
        self.clean_md_var = tk.BooleanVar(value=bool(self.settings.get("clean_markdown", True)))
        self.monitor_clip_var = tk.BooleanVar(value=bool(self.settings.get("monitor_clipboard", True)))
        self._last_clipboard_text = ""
        self._active_segments = []
        self._active_seg_idx = 0
        self._font_size = int(self.settings.get("font_size", 11))

        self.title(f"{APP_NAME} — Offline Neural Reader")
        self.geometry("1140x750")
        self.minsize(800, 560)
        self.configure(bg=COL_BG)

        # Load application window icon when present
        ico_path = os.path.join(ASSETS_DIR, "speakking.ico")
        if sys.platform == "win32" and os.path.isfile(ico_path):
            try:
                self.iconbitmap(ico_path)
            except Exception:
                pass

        self._style = ttk.Style(self)
        try:
            self._style.theme_use("clam")
        except Exception:
            pass

        self._build_menu()

        self.toolbar = TopToolbar(self, self)
        self.toolbar.pack(side="top", fill="x")

        self.container = tk.Frame(self, bg=COL_BG)
        self.container.pack(fill="both", expand=True)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        # Reader view (Editor + Speech Properties)
        self.reader_view = tk.Frame(self.container, bg=COL_BG)
        self.reader_view.grid(row=0, column=0, sticky="nsew")

        self.editor_pane = tk.Frame(self.reader_view, bg=COL_BG)
        self.editor_pane.pack(side="left", fill="both", expand=True, padx=(8, 4), pady=(6, 6))

        self.find_bar = tk.Frame(self.editor_pane, bg=CURRENT_THEME["panel"], bd=1, relief="solid")
        self.find_var = tk.StringVar()
        tk.Label(self.find_bar, text="Find:", bg=CURRENT_THEME["panel"], fg=CURRENT_THEME["text"], font=("Arial", 9)).pack(
            side="left", padx=(8, 4), pady=4
        )
        self.find_entry = tk.Entry(
            self.find_bar, textvariable=self.find_var, font=("Arial", 9), width=28, relief="solid", bd=1
        )
        self.find_entry.pack(side="left", padx=4, pady=4)
        self.find_entry.bind("<Return>", lambda _e: self.find_next())
        self.find_next_btn = tk.Button(
            self.find_bar, text="Next", command=self.find_next, relief="flat", font=("Arial", 8), padx=8, pady=2
        )
        self.find_next_btn.pack(side="left", padx=4)
        self.find_close_btn = tk.Button(
            self.find_bar, text="✕", command=self.hide_find_bar, relief="flat", font=("Arial", 8), padx=6, pady=2
        )
        self.find_close_btn.pack(side="right", padx=4)

        self.text_frame = tk.Frame(self.editor_pane, bg=COL_BG, bd=1, relief="solid")
        self.text_frame.pack(fill="both", expand=True)

        self.text_box = tk.Text(
            self.text_frame,
            wrap="word",
            undo=True,
            font=(EDITOR_FONT_FAMILY, self._font_size),
            padx=14,
            pady=12,
            bd=0,
            highlightthickness=0,
        )
        self.text_scroll = tk.Scrollbar(self.text_frame, orient="vertical", command=self.text_box.yview)
        self.text_box.configure(yscrollcommand=self.text_scroll.set)
        self.text_box.pack(side="left", fill="both", expand=True)
        self.text_scroll.pack(side="right", fill="y")
        self.text_box.bind("<KeyRelease>", lambda _e: self._update_doc_stats())
        self.text_box.bind("<Button-3>", self._show_context_menu)
        if sys.platform == "darwin":
            self.text_box.bind("<Button-2>", self._show_context_menu)
            self.text_box.bind("<Control-Button-1>", self._show_context_menu)

        self.props_panel = SpeechPropertiesPanel(self.reader_view, self)
        if self.props_visible:
            self.props_panel.pack(side="right", fill="y", padx=(4, 8), pady=(6, 6))
            self.props_panel.configure(width=290)
            self.props_panel.pack_propagate(False)

        self.credits_page = CreditsPage(self.container, self)
        self.credits_page.grid(row=0, column=0, sticky="nsew")

        self.status_bar = tk.Frame(self, bg=CURRENT_THEME["panel"], bd=1, relief="sunken")
        self.status_bar.pack(side="bottom", fill="x")
        self.status_lbl = tk.Label(
            self.status_bar, text="Initialising offline Kokoro-82M voice pack...", anchor="w", font=("Arial", 8), padx=8, pady=2
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.stats_lbl = tk.Label(self.status_bar, text="0 words", anchor="e", font=("Arial", 8), padx=8, pady=2)
        self.stats_lbl.pack(side="right")

        self._build_context_menu()
        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Prime initial clipboard snapshot before polling so stale text is never read unprompted on startup
        try:
            self._last_clipboard_text = self.clipboard_get()
        except Exception:
            self._last_clipboard_text = ""

        self._load_initial_document(initial_file)
        self.apply_theme()
        self.show_reader()
        self._load_voices_async()
        self.after(40, self._poll_engine_events)
        self.after(700, self._poll_clipboard)

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)
        mod_lbl = "Cmd" if sys.platform == "darwin" else "Ctrl"

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="New", accelerator=f"{mod_lbl}+N", command=self.new_document)
        file_menu.add_command(label="Open...", accelerator=f"{mod_lbl}+O", command=self.open_file)

        self.samples_menu = tk.Menu(file_menu, tearoff=0, postcommand=self._populate_samples_menu)
        file_menu.add_cascade(label="Sample Readings", menu=self.samples_menu)

        if os.path.isdir(LIQUID_FEED_DIR):
            self.book_menu = tk.Menu(file_menu, tearoff=0, postcommand=self._populate_book_menu)
            file_menu.add_cascade(label="Open Liquid Feed Book", menu=self.book_menu)

        file_menu.add_separator()
        file_menu.add_command(label="Save Text", accelerator=f"{mod_lbl}+S", command=self.save_file)
        file_menu.add_command(label="Save Text As...", accelerator=f"{mod_lbl}+Shift+S", command=self.save_file_as)
        file_menu.add_separator()
        file_menu.add_command(
            label="Save Speech as Audio (MP3 / WAV)...", accelerator=f"{mod_lbl}+E", command=self.open_export_dialog
        )
        file_menu.add_command(label="Batch Export Folder to Audio...", command=self.open_batch_export_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Undo", accelerator=f"{mod_lbl}+Z", command=lambda: self._safe_text_op("<<Undo>>"))
        edit_menu.add_command(label="Redo", accelerator=f"{mod_lbl}+Y", command=lambda: self._safe_text_op("<<Redo>>"))
        edit_menu.add_separator()
        edit_menu.add_command(label="Cut", accelerator=f"{mod_lbl}+X", command=lambda: self._safe_text_op("<<Cut>>"))
        edit_menu.add_command(label="Copy", accelerator=f"{mod_lbl}+C", command=lambda: self._safe_text_op("<<Copy>>"))
        edit_menu.add_command(label="Paste", accelerator=f"{mod_lbl}+V", command=lambda: self._safe_text_op("<<Paste>>"))
        edit_menu.add_command(
            label="Paste & Read Clipboard", accelerator=f"{mod_lbl}+Shift+V", command=self.paste_and_read
        )
        edit_menu.add_separator()
        edit_menu.add_command(label="Select All", accelerator=f"{mod_lbl}+A", command=self.select_all)
        edit_menu.add_command(label="Clear Text", command=self.new_document)
        edit_menu.add_command(label="Find...", accelerator=f"{mod_lbl}+F", command=self.show_find_bar)
        edit_menu.add_separator()
        edit_menu.add_checkbutton(
            label="Clean Markdown When Speaking",
            variable=self.clean_md_var,
            command=self._save_toggles,
        )
        menubar.add_cascade(label="Edit", menu=edit_menu)

        speech_menu = tk.Menu(menubar, tearoff=0)
        speech_menu.add_command(label="Play (Selection or From Cursor)", accelerator="F5", command=self.play_from_cursor)
        speech_menu.add_command(label="Play From Beginning", accelerator="Shift+F5", command=self.play_from_start)
        speech_menu.add_command(label="Pause / Resume", accelerator="F6", command=self.toggle_pause)
        speech_menu.add_command(label="Stop", accelerator="F7", command=self.stop_speech)
        speech_menu.add_separator()
        speech_menu.add_command(label="Previous Sentence", accelerator="Alt+Up", command=lambda: self.engine.skip(-1))
        speech_menu.add_command(label="Next Sentence", accelerator="Alt+Down", command=lambda: self.engine.skip(1))
        speech_menu.add_separator()
        speech_menu.add_command(label="Test Voice", command=self.test_voice)
        menubar.add_cascade(label="Speech", menu=speech_menu)

        tools_menu = tk.Menu(menubar, tearoff=0)
        tools_menu.add_command(label="Lexicon (Pronunciation Dictionary)...", command=self.open_lexicon_dialog)
        tools_menu.add_command(label="Voice Blender...", command=self.open_blender_dialog)
        tools_menu.add_separator()
        tools_menu.add_checkbutton(
            label="Auto-Read Copied Clipboard Text",
            variable=self.monitor_clip_var,
            command=self._toggle_clipboard_monitor,
        )
        tools_menu.add_command(label="Show / Hide Speech Properties", command=self.toggle_properties_panel)
        tools_menu.add_separator()
        tools_menu.add_command(label="Increase Text Size", accelerator=f"{mod_lbl}+=", command=lambda: self._zoom_text(1))
        tools_menu.add_command(label="Decrease Text Size", accelerator=f"{mod_lbl}+-", command=lambda: self._zoom_text(-1))
        menubar.add_cascade(label="Tools", menu=tools_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="Credits & Offline Guide", command=self.open_credits_tab)
        help_menu.add_command(label="About SpeakKing...", command=self.show_about_dialog)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

    def _populate_samples_menu(self) -> None:
        self.samples_menu.delete(0, "end")
        if not os.path.isdir(SAMPLES_DIR):
            self.samples_menu.add_command(label="(No bundled samples found)", state="disabled")
            return
        files = sorted(f for f in os.listdir(SAMPLES_DIR) if f.lower().endswith((".md", ".txt")))
        if not files:
            self.samples_menu.add_command(label="(No bundled samples found)", state="disabled")
            return
        for fname in files:
            full = os.path.join(SAMPLES_DIR, fname)
            label = os.path.splitext(fname)[0].replace("_", " ")
            self.samples_menu.add_command(label=label, command=lambda p=full: self.load_path(p))

    def _populate_book_menu(self) -> None:
        self.book_menu.delete(0, "end")
        if not os.path.isdir(LIQUID_FEED_DIR):
            self.book_menu.add_command(label="(Liquid_Feed_Manuscript folder not found)", state="disabled")
            return
        files = sorted(f for f in os.listdir(LIQUID_FEED_DIR) if f.lower().endswith(".md"))
        if not files:
            self.book_menu.add_command(label="(No markdown chapters found)", state="disabled")
            return
        for fname in files:
            full = os.path.join(LIQUID_FEED_DIR, fname)
            label = fname.replace("_", " ").replace(".md", "")
            self.book_menu.add_command(label=label, command=lambda p=full: self.load_path(p))

    def _build_context_menu(self) -> None:
        self.ctx_menu = tk.Menu(self, tearoff=0)
        self.ctx_menu.add_command(label="Speak Selection / From Cursor", command=self.play_from_cursor)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Cut", command=lambda: self._safe_text_op("<<Cut>>"))
        self.ctx_menu.add_command(label="Copy", command=lambda: self._safe_text_op("<<Copy>>"))
        self.ctx_menu.add_command(label="Paste", command=lambda: self._safe_text_op("<<Paste>>"))
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Add Selection to Lexicon...", command=self._add_selection_to_lexicon)

    def _show_context_menu(self, event) -> None:
        try:
            self.ctx_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.ctx_menu.grab_release()

    def _bind_shortcuts(self) -> None:
        prefixes = ["Control", "Command"] if sys.platform == "darwin" else ["Control"]
        for p in prefixes:
            self.bind(f"<{p}-n>", lambda _e: self.new_document())
            self.bind(f"<{p}-o>", lambda _e: self.open_file())
            self.bind(f"<{p}-s>", lambda _e: self.save_file())
            self.bind(f"<{p}-S>", lambda _e: self.save_file_as())
            self.bind(f"<{p}-e>", lambda _e: self.open_export_dialog())
            self.bind(f"<{p}-f>", lambda _e: self.show_find_bar())
            self.bind(f"<{p}-a>", lambda _e: (self.select_all(), "break")[1])
            self.bind(f"<{p}-Shift-V>", lambda _e: self.paste_and_read())
            self.bind(f"<{p}-equal>", lambda _e: self._zoom_text(1))
            self.bind(f"<{p}-plus>", lambda _e: self._zoom_text(1))
            self.bind(f"<{p}-minus>", lambda _e: self._zoom_text(-1))
        self.bind("<F5>", lambda _e: self.play_from_cursor())
        self.bind("<Shift-F5>", lambda _e: self.play_from_start())
        self.bind("<F6>", lambda _e: self.toggle_pause())
        self.bind("<F7>", lambda _e: self.stop_speech())
        self.bind("<Alt-Up>", lambda _e: self.engine.skip(-1))
        self.bind("<Alt-Down>", lambda _e: self.engine.skip(1))

    def _safe_text_op(self, event_name: str) -> None:
        try:
            self.text_box.event_generate(event_name)
        except tk.TclError:
            pass
        self.after(20, self._update_doc_stats)

    def _zoom_text(self, delta: int) -> None:
        self._font_size = max(8, min(26, self._font_size + delta))
        self.text_box.configure(font=(EDITOR_FONT_FAMILY, self._font_size))
        self.settings["font_size"] = self._font_size
        save_settings(self.settings)

    def _load_initial_document(self, initial_file: str | None) -> None:
        target = initial_file if (initial_file and os.path.isfile(initial_file)) else SAMPLE_PATH
        if os.path.isfile(target):
            self.load_path(target)
        else:
            self._update_doc_stats()

    def _load_voices_async(self) -> None:
        tier = self.settings.get("model_tier", "fp32")

        def worker():
            try:
                voices = self.engine.list_voices(tier)
                self.engine.event_queue.put(("voices_ready", voices, tier))
            except Exception as exc:
                self.engine.event_queue.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def refresh_voice_list(self) -> None:
        try:
            tier = self.props_panel.tier_var.get()
            voices = self.engine.list_voices(tier)
            self.available_voices = voices
            self.props_panel.populate_voices(voices, self.settings.get("voice", "bm_george"))
        except Exception as exc:
            mb.showerror("Voice List Error", str(exc), parent=self)

    # ─── Theme Management ────────────────────────────────────────────────────
    def set_theme(self, mode: str) -> None:
        mode = "Dark" if str(mode).lower() == "dark" else "Light"
        self.settings["theme"] = mode
        save_settings(self.settings)
        apply_theme_globals(mode)
        self.apply_theme()

    def toggle_theme(self) -> None:
        self.set_theme("Light" if CURRENT_THEME_MODE == "Dark" else "Dark")

    def apply_theme(self) -> None:
        self.configure(bg=COL_BG)
        self.container.configure(bg=COL_BG)
        self.reader_view.configure(bg=COL_BG)
        self.editor_pane.configure(bg=COL_BG)
        self.text_frame.configure(bg=COL_BG)

        self.text_box.configure(
            bg=CURRENT_THEME["text_bg"],
            fg=CURRENT_THEME["text_fg"],
            insertbackground=CURRENT_THEME["text_fg"],
            selectbackground=COL_B,
            selectforeground=CURRENT_THEME["text"],
        )
        self.text_box.tag_configure(
            "speaking",
            background=CURRENT_THEME["speak_hl_bg"],
            foreground=CURRENT_THEME["speak_hl_fg"],
        )
        self.text_scroll.configure(
            bg=COL_BG, troughcolor=COL_BG, activebackground=COL_NEW, highlightthickness=0, bd=0
        )

        self.find_bar.configure(bg=CURRENT_THEME["panel"])
        for w in self.find_bar.winfo_children():
            if isinstance(w, tk.Label):
                w.configure(bg=CURRENT_THEME["panel"], fg=CURRENT_THEME["text"])
            elif isinstance(w, tk.Entry):
                w.configure(
                    bg=CURRENT_THEME["entry_bg"],
                    fg=CURRENT_THEME["entry_fg"],
                    insertbackground=CURRENT_THEME["entry_fg"],
                )
            elif isinstance(w, tk.Button):
                w.configure(bg=COL_EDIT, fg=CURRENT_THEME["text"])

        self.status_bar.configure(bg=CURRENT_THEME["panel"])
        self.status_lbl.configure(bg=CURRENT_THEME["panel"], fg=CURRENT_THEME["text"])
        self.stats_lbl.configure(bg=CURRENT_THEME["panel"], fg=CURRENT_THEME["muted"])

        self._style.configure(
            "TCombobox",
            fieldbackground=CURRENT_THEME["entry_bg"],
            background=COL_EDIT,
            foreground=CURRENT_THEME["entry_fg"],
            arrowcolor=CURRENT_THEME["text"],
        )
        self._style.map(
            "TCombobox",
            fieldbackground=[("readonly", CURRENT_THEME["entry_bg"])],
            foreground=[("readonly", CURRENT_THEME["entry_fg"])],
            selectbackground=[("readonly", CURRENT_THEME["entry_bg"])],
            selectforeground=[("readonly", CURRENT_THEME["entry_fg"])],
        )

        self.toolbar.refresh_theme()
        self.props_panel.refresh_theme()
        self.credits_page.refresh_theme()

    # ─── Navigation & Panels ─────────────────────────────────────────────────
    def show_credits(self) -> None:
        self.credits_page.refresh_theme()
        self.credits_page.tkraise()

    def show_reader(self) -> None:
        self.reader_view.tkraise()

    def open_credits_tab(self) -> None:
        self.toolbar.on_credits = True
        self.toolbar.refresh_theme()
        self.show_credits()

    def toggle_properties_panel(self) -> None:
        self.props_visible = not self.props_visible
        if self.props_visible:
            self.props_panel.pack(side="right", fill="y", padx=(4, 8), pady=(6, 6))
            self.props_panel.configure(width=290)
            self.props_panel.pack_propagate(False)
        else:
            self.props_panel.pack_forget()
        self.settings["show_properties"] = self.props_visible
        save_settings(self.settings)
        self.toolbar.refresh_theme()

    def show_find_bar(self) -> None:
        self.find_bar.pack(side="top", fill="x", pady=(0, 6), before=self.text_frame)
        self.find_entry.focus_set()

    def hide_find_bar(self) -> None:
        self.find_bar.pack_forget()
        self.text_box.focus_set()

    def find_next(self) -> None:
        query = self.find_var.get()
        if not query:
            return
        start = self.text_box.index("insert")
        idx = self.text_box.search(query, start, stopindex="end", nocase=True)
        if not idx:
            idx = self.text_box.search(query, "1.0", stopindex="end", nocase=True)
        if idx:
            end_idx = f"{idx}+{len(query)}c"
            self.text_box.tag_remove("sel", "1.0", "end")
            self.text_box.tag_add("sel", idx, end_idx)
            self.text_box.mark_set("insert", end_idx)
            self.text_box.see(idx)

    # ─── Document Operations ─────────────────────────────────────────────────
    def new_document(self) -> None:
        self.stop_speech()
        self.text_box.delete("1.0", "end")
        self.current_file = None
        self.title(f"{APP_NAME} — Untitled")
        self._update_doc_stats()
        self.set_status("Started a new blank document.")

    def open_file(self) -> None:
        path = fd.askopenfilename(
            parent=self,
            title="Open Text or Markdown Document",
            filetypes=[
                ("Text & Markdown", "*.txt *.md *.markdown"),
                ("HTML Files", "*.html *.htm"),
                ("All Files", "*.*"),
            ],
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        self.stop_speech()
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fp:
                content = fp.read()
            if path.lower().endswith((".html", ".htm")):
                content = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", content, flags=re.S | re.I)
                content = re.sub(r"<[^>]+>", " ", content)
                content = re.sub(r"[ \t]+", " ", content)
            self.text_box.delete("1.0", "end")
            self.text_box.insert("1.0", content)
            self.current_file = path
            self.title(f"{APP_NAME}  ·  {os.path.basename(path)}")
            self.show_reader()
            self.toolbar.set_credits_off()
            self._update_doc_stats()
            self.set_status(f"Loaded {os.path.basename(path)}")
        except Exception as exc:
            mb.showerror("Open File Error", str(exc), parent=self)

    def save_file(self) -> None:
        if not self.current_file:
            self.save_file_as()
            return
        try:
            with open(self.current_file, "w", encoding="utf-8") as fp:
                fp.write(self.text_box.get("1.0", "end-1c"))
            self.set_status(f"Saved {os.path.basename(self.current_file)}")
        except Exception as exc:
            mb.showerror("Save Error", str(exc), parent=self)

    def save_file_as(self) -> None:
        path = fd.asksaveasfilename(
            parent=self,
            title="Save Document As",
            defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("Markdown Files", "*.md"), ("All Files", "*.*")],
        )
        if not path:
            return
        self.current_file = path
        self.save_file()
        self.title(f"{APP_NAME}  ·  {os.path.basename(path)}")

    def select_all(self) -> None:
        self.text_box.tag_add("sel", "1.0", "end-1c")
        self.text_box.focus_set()

    def _update_doc_stats(self) -> None:
        txt = self.text_box.get("1.0", "end-1c")
        words = len(txt.split())
        speed = max(0.5, float(self.props_panel.speed_var.get()))
        mins = words / (165.0 * speed)
        self.stats_lbl.config(text=f"{words:,} words  ·  ~{mins:.1f} min listen")

    def set_status(self, msg: str) -> None:
        self.status_lbl.config(text=msg)

    # ─── Speech Properties & Controls ────────────────────────────────────────
    def _current_voice_params(self) -> tuple[str, float, float, float, str]:
        voice_id = self.props_panel.get_selected_voice_id()
        pitch = float(self.props_panel.pitch_var.get())
        speed = float(self.props_panel.speed_var.get())
        volume = float(self.props_panel.vol_var.get()) / 100.0
        tier = self.props_panel.tier_var.get()
        return voice_id, pitch, speed, volume, tier

    def apply_properties(self) -> None:
        voice_id, pitch, speed, volume, tier = self._current_voice_params()
        old_tier = self.settings.get("model_tier", "fp32")
        self.settings.update(
            {
                "voice": voice_id,
                "pitch": pitch,
                "speed": speed,
                "volume": volume,
                "model_tier": tier,
                "clean_markdown": bool(self.clean_md_var.get()),
            }
        )
        save_settings(self.settings)
        self.engine.set_volume(volume)
        self._update_doc_stats()
        if tier != old_tier:
            self.set_status(f"Switching offline neural model to {tier.upper()}...")
            self._load_voices_async()
        else:
            self.set_status(f"Applied settings: {voice_id}, pitch {pitch:+.1f} st, speed {speed:.2f}x")

    def reset_properties(self) -> None:
        self.props_panel.pitch_var.set(0.0)
        self.props_panel.speed_var.set(1.0)
        self.props_panel.vol_var.set(100)
        self.props_panel.tier_var.set("fp32")
        self.props_panel._update_slider_labels()
        self.props_panel.refresh_theme()
        if self.available_voices:
            self.props_panel.populate_voices(self.available_voices, "bm_george")
        self.apply_properties()

    def _save_toggles(self) -> None:
        self.settings["clean_markdown"] = bool(self.clean_md_var.get())
        self.settings["monitor_clipboard"] = bool(self.monitor_clip_var.get())
        save_settings(self.settings)

    def toggle_clipboard_button(self) -> None:
        self.monitor_clip_var.set(not self.monitor_clip_var.get())
        self._toggle_clipboard_monitor()

    def _toggle_clipboard_monitor(self) -> None:
        self._save_toggles()
        self.toolbar.refresh_theme()
        if self.monitor_clip_var.get():
            try:
                self._last_clipboard_text = self.clipboard_get()
            except Exception:
                self._last_clipboard_text = ""
            self.set_status("Auto-Read Copied Clipboard Text: ON (saved for future launches).")
        else:
            self.set_status("Auto-Read Copied Clipboard Text: OFF (saved for future launches).")

    def _poll_clipboard(self) -> None:
        if self.monitor_clip_var.get():
            try:
                cur = self.clipboard_get()
                if cur and cur != self._last_clipboard_text and len(cur.strip()) > 2:
                    self._last_clipboard_text = cur
                    self.text_box.delete("1.0", "end")
                    self.text_box.insert("1.0", cur)
                    self._update_doc_stats()
                    self.play_from_start()
            except Exception:
                pass
        self.after(700, self._poll_clipboard)

    def paste_and_read(self) -> None:
        try:
            clip = self.clipboard_get()
        except Exception:
            mb.showinfo("Clipboard", "Clipboard has no plain text to read.", parent=self)
            return
        if clip.strip():
            self._last_clipboard_text = clip
            self.text_box.delete("1.0", "end")
            self.text_box.insert("1.0", clip)
            self._update_doc_stats()
            self.play_from_start()

    def test_voice(self) -> None:
        self.apply_properties()
        sample = "Good evening. SpeakKing is running completely offline using the Kokoro neural voice engine."
        self.speak_quick_text(sample)

    def speak_quick_text(self, text: str) -> None:
        voice_id, pitch, speed, volume, tier = self._current_voice_params()
        segs = segment_text(
            text, base_offset=0, clean_markdown=False, lexicon=self.engine.lexicon
        )
        if segs:
            self._active_segments = []
            self.engine.start_playback(segs, voice_id, speed, pitch, volume, tier=tier, start_index=0)

    def _prepare_segments(self, from_cursor: bool) -> tuple[list, int]:
        full_text = self.text_box.get("1.0", "end-1c")
        if not full_text.strip():
            return [], 0

        try:
            sel_start = self.text_box.index("sel.first")
            sel_end = self.text_box.index("sel.last")
            start_off = len(self.text_box.get("1.0", sel_start))
            selected_text = self.text_box.get(sel_start, sel_end)
            segs = segment_text(
                selected_text,
                base_offset=start_off,
                clean_markdown=bool(self.clean_md_var.get()),
                lexicon=self.engine.lexicon,
            )
            return segs, 0
        except tk.TclError:
            pass

        segs = segment_text(
            full_text,
            base_offset=0,
            clean_markdown=bool(self.clean_md_var.get()),
            lexicon=self.engine.lexicon,
        )
        if not segs or not from_cursor:
            return segs, 0

        cursor_off = len(self.text_box.get("1.0", "insert"))
        start_idx = 0
        for i, seg in enumerate(segs):
            if seg.end_offset > cursor_off:
                start_idx = i
                break
        return segs, start_idx

    def play_from_cursor(self) -> None:
        if self.engine.state == "paused":
            self.engine.resume()
            return
        self.apply_properties()
        segs, start_idx = self._prepare_segments(from_cursor=True)
        if not segs:
            mb.showinfo("SpeakKing", "There is no speakable text in the editor.", parent=self)
            return
        voice_id, pitch, speed, volume, tier = self._current_voice_params()
        self._active_segments = segs
        self.engine.start_playback(
            segs, voice_id, speed, pitch, volume, tier=tier, start_index=start_idx
        )

    def play_from_start(self) -> None:
        self.apply_properties()
        self.text_box.tag_remove("sel", "1.0", "end")
        segs, _ = self._prepare_segments(from_cursor=False)
        if not segs:
            mb.showinfo("SpeakKing", "There is no speakable text in the editor.", parent=self)
            return
        voice_id, pitch, speed, volume, tier = self._current_voice_params()
        self._active_segments = segs
        self.engine.start_playback(segs, voice_id, speed, pitch, volume, tier=tier, start_index=0)

    def toggle_pause(self) -> None:
        self.engine.toggle_pause()

    def stop_speech(self) -> None:
        self.engine.stop()
        self.text_box.tag_remove("speaking", "1.0", "end")
        self.toolbar.update_playback_state("stopped")
        self.set_status("Stopped.")

    # ─── Audio Export ────────────────────────────────────────────────────────
    def open_export_dialog(self) -> None:
        self.apply_properties()
        segs, _ = self._prepare_segments(from_cursor=False)
        if not segs:
            mb.showinfo("Save Speech as Audio", "Enter or open some text first.", parent=self)
            return

        mp3_ok = supports_mp3_export()
        filetypes = [("WAV Audio (Lossless 24kHz)", "*.wav")]
        if mp3_ok:
            filetypes.insert(0, ("MP3 Audio (High Quality)", "*.mp3"))
        filetypes.extend([("FLAC Lossless", "*.flac"), ("OGG Vorbis", "*.ogg")])

        initial_name = "spoken_audio"
        if self.current_file:
            initial_name = os.path.splitext(os.path.basename(self.current_file))[0]

        out_path = fd.asksaveasfilename(
            parent=self,
            title="Save Speech as Audio File",
            initialfile=initial_name,
            defaultextension=".mp3" if mp3_ok else ".wav",
            filetypes=filetypes,
        )
        if not out_path:
            return

        voice_id, pitch, speed, volume, tier = self._current_voice_params()
        dlg = ExportProgressDialog(self, "Exporting Offline Audio")
        progress_q: queue.Queue = queue.Queue()

        def worker():
            try:
                self.engine.export_to_file(
                    segs,
                    out_path,
                    voice_id=voice_id,
                    speed=speed,
                    pitch_semitones=pitch,
                    volume=volume,
                    tier=tier,
                    progress_cb=lambda d, t: progress_q.put(("prog", d, t)),
                    cancel_event=dlg.cancel_event,
                )
                progress_q.put(("done", out_path))
            except Exception as exc:
                progress_q.put(("err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

        def poll_export():
            if not dlg.winfo_exists():
                return
            try:
                while True:
                    msg = progress_q.get_nowait()
                    if msg[0] == "prog":
                        dlg.set_progress(msg[1], msg[2])
                    elif msg[0] == "done":
                        dlg.destroy()
                        self.set_status(f"Exported audio to {os.path.basename(msg[1])}")
                        mb.showinfo("Export Complete", f"Audio saved cleanly to:\n{msg[1]}", parent=self)
                        return
                    elif msg[0] == "err":
                        dlg.destroy()
                        if "cancelled" not in msg[1].lower():
                            mb.showerror("Export Error", msg[1], parent=self)
                        self.set_status("Audio export stopped.")
                        return
            except queue.Empty:
                pass
            self.after(60, poll_export)

        self.after(60, poll_export)

    def open_batch_export_dialog(self) -> None:
        self.apply_properties()
        src_dir = fd.askdirectory(
            parent=self,
            title="Select Source Folder of .txt / .md Files",
            initialdir=LIQUID_FEED_DIR if os.path.isdir(LIQUID_FEED_DIR) else _BASE_DIR,
        )
        if not src_dir:
            return
        candidates = sorted(
            f for f in os.listdir(src_dir)
            if f.lower().endswith((".md", ".txt")) and not f.lower().startswith("the_liquid_feed_complete")
        )
        if not candidates:
            mb.showinfo("Batch Export", "No .md or .txt files found in that folder.", parent=self)
            return
        out_dir = fd.askdirectory(parent=self, title="Select Output Folder for Audio Files")
        if not out_dir:
            return

        ext = ".mp3" if supports_mp3_export() else ".wav"
        voice_id, pitch, speed, volume, tier = self._current_voice_params()
        clean_md = bool(self.clean_md_var.get())
        dlg = ExportProgressDialog(self, f"Batch Exporting {len(candidates)} Files")
        progress_q: queue.Queue = queue.Queue()

        def worker():
            try:
                for file_idx, fname in enumerate(candidates, start=1):
                    if dlg.cancel_event.is_set():
                        raise InterruptedError("Batch export cancelled.")
                    with open(os.path.join(src_dir, fname), "r", encoding="utf-8", errors="replace") as fp:
                        txt = fp.read()
                    segs = segment_text(txt, clean_markdown=clean_md, lexicon=self.engine.lexicon)
                    if not segs:
                        continue
                    out_file = os.path.join(out_dir, os.path.splitext(fname)[0] + ext)
                    self.engine.export_to_file(
                        segs,
                        out_file,
                        voice_id=voice_id,
                        speed=speed,
                        pitch_semitones=pitch,
                        volume=volume,
                        tier=tier,
                        progress_cb=lambda d, t, fi=file_idx, fn=fname: progress_q.put(
                            ("prog", d, t, f"File {fi}/{len(candidates)}: {fn} ({d}/{t})")
                        ),
                        cancel_event=dlg.cancel_event,
                    )
                progress_q.put(("done", out_dir, len(candidates)))
            except Exception as exc:
                progress_q.put(("err", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

        def poll_batch():
            if not dlg.winfo_exists():
                return
            try:
                while True:
                    msg = progress_q.get_nowait()
                    if msg[0] == "prog":
                        dlg.set_progress(msg[1], msg[2], msg[3])
                    elif msg[0] == "done":
                        dlg.destroy()
                        mb.showinfo(
                            "Batch Export Complete",
                            f"Exported {msg[2]} files into:\n{msg[1]}",
                            parent=self,
                        )
                        return
                    elif msg[0] == "err":
                        dlg.destroy()
                        if "cancelled" not in msg[1].lower():
                            mb.showerror("Batch Export Error", msg[1], parent=self)
                        return
            except queue.Empty:
                pass
            self.after(60, poll_batch)

        self.after(60, poll_batch)

    # ─── Dialog Launchers ────────────────────────────────────────────────────
    def open_lexicon_dialog(self) -> None:
        LexiconDialog(self, self)

    def _add_selection_to_lexicon(self) -> None:
        try:
            selected = self.text_box.get("sel.first", "sel.last").strip()
        except tk.TclError:
            selected = ""
        dlg = LexiconDialog(self, self)
        if selected:
            dlg.find_var.set(selected)
            dlg.rep_entry.focus_set()

    def open_blender_dialog(self) -> None:
        if not self.available_voices:
            mb.showinfo("Voice Blender", "Voices are still loading; please wait a moment.", parent=self)
            return
        VoiceBlenderDialog(self, self)

    def show_about_dialog(self) -> None:
        AboutDialog(self, self)

    # ─── Engine Event Polling ────────────────────────────────────────────────
    def _poll_engine_events(self) -> None:
        try:
            while True:
                ev = self.engine.event_queue.get_nowait()
                kind = ev[0]
                if kind == "voices_ready":
                    voices, tier = ev[1], ev[2]
                    self.available_voices = voices
                    self.props_panel.populate_voices(voices, self.settings.get("voice", "bm_george"))
                    self.set_status(
                        f"Ready · Kokoro-82M Offline ({tier.upper()}) · {len(voices)} neural voices"
                    )
                elif kind == "state":
                    state = ev[1]
                    self.toolbar.update_playback_state(state)
                    if state == "loading":
                        self.set_status("Warming up offline neural voice...")
                    elif state == "paused":
                        self.set_status("Paused.")
                    elif state == "stopped":
                        self.text_box.tag_remove("speaking", "1.0", "end")
                elif kind == "chunk":
                    idx, total, start_off, end_off = ev[1], ev[2], ev[3], ev[4]
                    self._active_seg_idx = idx
                    self.text_box.tag_remove("speaking", "1.0", "end")
                    if self._active_segments:
                        s_idx = f"1.0+{start_off}c"
                        e_idx = f"1.0+{end_off}c"
                        self.text_box.tag_add("speaking", s_idx, e_idx)
                        self.text_box.see(s_idx)
                    self.set_status(
                        f"Speaking sentence {idx + 1} of {total} · {self.props_panel.get_selected_voice_id()}"
                    )
                elif kind == "done":
                    self.text_box.tag_remove("speaking", "1.0", "end")
                    self.set_status("Finished reading.")
                elif kind == "error":
                    mb.showerror("SpeakKing Audio Engine", ev[1], parent=self)
                    self.set_status("Ready.")
        except queue.Empty:
            pass
        self.after(40, self._poll_engine_events)

    def _on_close(self) -> None:
        self.engine.stop()
        save_settings(self.settings)
        self.destroy()


def run_gui_self_test(app: UI_Controller) -> None:
    """Automated self-check verifying offline engine, MP3 export, clipboard persistence, & Credits."""
    import tempfile

    try:
        # 1. Verify default Auto-Copy is ON and toggles persist
        orig_clip = bool(app.monitor_clip_var.get())
        assert orig_clip is True, f"Expected default monitor_clipboard=True, got {orig_clip}"
        assert app.toolbar.autocopy_btn.cget("text") == "📋 Auto-Copy: ON"

        app.toggle_clipboard_button()
        assert app.monitor_clip_var.get() is False
        assert load_settings()["monitor_clipboard"] is False
        assert app.toolbar.autocopy_btn.cget("text") == "📋 Auto-Copy: OFF"

        app.toggle_clipboard_button()
        assert app.monitor_clip_var.get() is True
        assert load_settings()["monitor_clipboard"] is True

        # 2. Verify theme toggle & CreditsPage (Antigravity + PasteKing link)
        app.toggle_theme()
        app.update_idletasks()
        app.toggle_theme()
        app.open_credits_tab()
        app.update_idletasks()
        credits_texts = [
            w.cget("text") for w in app.credits_page.sf.inner.winfo_children() if isinstance(w, (tk.Label, tk.Button))
        ]
        assert any("Antigravity" in t for t in credits_texts), "Missing Antigravity credit"
        assert any("pasteking.html" in t for t in credits_texts), "Missing PasteKing link"
        app.toolbar.toggle_credits()
        app.update_idletasks()

        # 3. Verify offline synthesis + pure-NumPy pitch DSP + native MP3/WAV export
        segs = segment_text("SpeakKing offline release check.", clean_markdown=True)
        wav, sr = app.engine.synthesize_chunk(segs[0].spoken_text, "bm_george", speed=1.1, pitch_semitones=2.0)
        assert sr == 24000 and len(wav) > 8000
        with tempfile.TemporaryDirectory() as tmpd:
            mp3_p = os.path.join(tmpd, "check.mp3")
            wav_p = os.path.join(tmpd, "check.wav")
            app.engine.export_to_file(segs, mp3_p, "bm_george", 1.0, 0.0, 1.0, "fp32")
            app.engine.export_to_file(segs, wav_p, "bm_george", 1.0, 0.0, 1.0, "fp32")
            assert os.path.getsize(mp3_p) > 2000 and os.path.getsize(wav_p) > 8000

        print("SPEAKKING RELEASE SELF-TEST PASSED")
    finally:
        app._on_close()


if __name__ == "__main__":
    cli_file = next((a for a in sys.argv[1:] if not a.startswith("-")), None)
    app = UI_Controller(initial_file=cli_file)
    if "--test" in sys.argv:
        app.after(600, lambda: run_gui_self_test(app))
    app.mainloop()
