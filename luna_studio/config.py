"""Global user settings in ~/.config/luna_studio/settings.json (outside the repo)."""
import copy
import json
import os
import threading

from .render import MusicSettings, RenderSettings


def default_config_dir() -> str:
    return os.environ.get("LUNA_STUDIO_HOME") or os.path.join(os.path.expanduser("~"), ".config", "luna_studio")


DEFAULT_SETTINGS = {
    "render": {"resolution": "1920x1080", "fps": 2, "preset": "veryfast", "crf": 18,
               "pad_color": "black", "audio_bitrate": "256k", "loudnorm": False},
    "music": {"intro_mode": "clip", "intro_seconds": 20.0, "intro_fade": 3.0, "outro_fade_in": 0.0,
              "gap_seconds": 0.5, "volume_db": 0.0},
    "music_exts": [".mp3"],
    "last_workdir": "",
    "downloads_dir": os.path.join(os.path.expanduser("~"), "Downloads"),
    "import_days": 7,
    "narration_commands": {},
    "notebooklm_prompts": [
        {"name": "語音摘要（說故事）",
         "text": "請用溫柔、緩慢的睡前故事語氣，完整講述《{title}》這一集的故事內容，"
                 "保留角色對話與情節順序，不要評論或分析。語言：繁體中文（台灣）。"},
        {"name": "資訊圖表／封面",
         "text": "為《{title}》製作一張溫暖的童書插畫風格封面，呈現本集主要角色與場景，"
                 "畫面乾淨、適合 YouTube 縮圖。"},
    ],
    "theme_song_prompt": (
        "請為兒童睡前故事 {series} {ep}〈{title}〉創作一首約兩分鐘的主題曲，可同時當片頭與片尾。\n"
        "本集內容：{synopsis}\n"
        "風格：溫暖、輕柔的木吉他與鋼琴民謠，節奏緩慢、適合睡前；"
        "歌詞使用繁體中文（台灣），副歌簡短好記，不提及真實人物或品牌。"),
    "youtube": {
        "privacy": "private",
        "category_id": "24",
        "made_for_kids": False,
        "language": "zh-TW",
        "notify_subscribers": False,
        "title_template": "{ep} {title}",
        "description_template": "{series}｜{ep} {title}\n\n{script_subtitle}\n\n{synopsis}\n\n{chapters}\n\n#睡前故事 #{series}",
        "music_title_template": "{title}｜{series} 主題曲",
        "music_description_template": "{series} 主題曲《{title}》",
        "tags": "睡前故事,podcast",
        "daily_upload_limit": 5,   # YouTube quota: ~6 uploads/day/project; 0 = no limit (S13-3)
    },
}


def _deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class SettingsStore:
    def __init__(self, config_dir: str = None):
        self.dir = config_dir or default_config_dir()
        self.path = os.path.join(self.dir, "settings.json")
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
            return _deep_merge(DEFAULT_SETTINGS, stored if isinstance(stored, dict) else {})
        except (OSError, ValueError):
            return copy.deepcopy(DEFAULT_SETTINGS)

    def get(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def render_settings(self) -> RenderSettings:
        return RenderSettings.from_dict(self.get()["render"]).validate()

    def music_settings(self) -> MusicSettings:
        return MusicSettings.from_dict(self.get()["music"]).validate()

    def update(self, patch: dict):
        unknown = set(patch) - set(DEFAULT_SETTINGS)
        if unknown:
            raise ValueError(f"未知的設定: {', '.join(sorted(unknown))}")
        with self._lock:
            merged = _deep_merge(self._data, patch)
            RenderSettings.from_dict(merged["render"]).validate()
            MusicSettings.from_dict(merged["music"]).validate()
            limit = merged["youtube"].get("daily_upload_limit", 0)
            if not isinstance(limit, int) or isinstance(limit, bool) or not 0 <= limit <= 50:
                raise ValueError("每日上傳上限需為 0–50 的整數（0＝不限制）")
            from .narration import CommandProvider
            for key, config in (merged.get("narration_commands") or {}).items():
                CommandProvider(key, config)
            self._data = merged
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            tmp = self.path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
