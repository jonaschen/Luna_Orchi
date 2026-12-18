"""Pure construction of ffmpeg commands: still image + [intro] + narration + [outro].

Nothing here runs a process; the job runner executes the returned command.
"""
import re
from dataclasses import dataclass, fields
from typing import List, Optional

PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast",
           "medium", "slow", "slower", "veryslow")
_COLOR_RE = re.compile(r"^(#|0x)?[0-9A-Za-z]{1,32}(@[0-9.]+)?$")


def _coerce(cls, data: dict):
    values = {}
    for f in fields(cls):
        if f.name in (data or {}):
            default = f.default
            raw = data[f.name]
            if isinstance(default, bool):  # bool("false") would be True
                values[f.name] = raw is True or str(raw).strip().lower() in ("true", "1", "on", "yes")
            else:
                values[f.name] = type(default)(raw) if default is not None and raw is not None else raw
    return cls(**values)


@dataclass
class RenderSettings:
    resolution: str = "1920x1080"
    fps: int = 2
    preset: str = "veryfast"
    crf: int = 18
    pad_color: str = "black"
    audio_bitrate: str = "256k"
    loudnorm: bool = False   # EBU R128 single pass to YouTube-friendly loudness; off keeps `-c:a copy`

    @classmethod
    def from_dict(cls, data):
        return _coerce(cls, data)

    @property
    def size(self):
        w, h = self.resolution.split("x")
        return int(w), int(h)

    def validate(self):
        if not re.fullmatch(r"\d{2,5}x\d{2,5}", self.resolution or ""):
            raise ValueError(f"解析度格式錯誤: {self.resolution}")
        if not 1 <= int(self.fps) <= 60:
            raise ValueError(f"FPS 超出範圍: {self.fps}")
        if self.preset not in PRESETS:
            raise ValueError(f"不支援的 preset: {self.preset}")
        if not 0 <= int(self.crf) <= 51:
            raise ValueError(f"CRF 必須在 0–51: {self.crf}")
        if not _COLOR_RE.match(self.pad_color or ""):
            raise ValueError(f"填充顏色格式錯誤: {self.pad_color}")
        if not re.fullmatch(r"\d{2,3}k", self.audio_bitrate or ""):
            raise ValueError(f"音訊位元率格式錯誤: {self.audio_bitrate}")
        return self


@dataclass
class MusicSettings:
    intro_mode: str = "clip"      # "clip" = first N seconds with fade-out, "full" = whole track
    intro_seconds: float = 20.0
    intro_fade: float = 3.0
    outro_fade_in: float = 0.0
    gap_seconds: float = 0.5
    volume_db: float = 0.0

    @classmethod
    def from_dict(cls, data):
        return _coerce(cls, data)

    def validate(self):
        if self.intro_mode not in ("clip", "full"):
            raise ValueError(f"片頭模式錯誤: {self.intro_mode}")
        for name in ("intro_seconds", "intro_fade", "outro_fade_in", "gap_seconds"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} 不可為負數")
        if not -30 <= self.volume_db <= 20:
            raise ValueError("音樂音量需在 -30 到 +20 dB")
        return self


@dataclass
class AudioSegment:
    path: str
    duration: Optional[float]
    codec: Optional[str] = None


@dataclass
class RenderPlan:
    cmd: List[str]
    total_duration: float


LOUDNORM_FILTER = "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000"  # loudnorm resamples to 192 kHz internally


def _num(value: float) -> str:
    """Format seconds without trailing zeros: 17.0 -> '17', 1.5 -> '1.5'."""
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _require_duration(segment: AudioSegment, label: str) -> float:
    if not segment.duration or segment.duration <= 0:
        raise ValueError(f"無法取得{label}長度: {segment.path}")
    return float(segment.duration)


def _segment_length(role: str, duration: float, music: MusicSettings) -> float:
    if role == "intro" and music.intro_mode == "clip":
        return min(duration, float(music.intro_seconds))
    return duration


def audio_timeline(main: float, music: MusicSettings, intro: Optional[float] = None,
                   outro: Optional[float] = None) -> List[tuple]:
    """[(role, start, length)] of the rendered audio — the same arithmetic plan_render uses."""
    ordered = ([("intro", intro)] if intro else []) + [("main", main)] + ([("outro", outro)] if outro else [])
    out, t = [], 0.0
    for index, (role, duration) in enumerate(ordered):
        length = _segment_length(role, float(duration), music)
        out.append((role, round(t, 3), round(length, 3)))
        t += length + (float(music.gap_seconds) if index < len(ordered) - 1 else 0.0)
    return out


def plan_render(image: str, main: AudioSegment, output: str,
                render: RenderSettings, music: MusicSettings,
                intro: Optional[AudioSegment] = None,
                outro: Optional[AudioSegment] = None) -> RenderPlan:
    render.validate()
    music.validate()
    width, height = render.size
    video_chain = (f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={render.pad_color},"
                   f"format=yuv420p[v]")

    main_duration = _require_duration(main, "旁白")
    head = ["ffmpeg", "-y", "-hide_banner", "-loop", "1", "-framerate", str(render.fps), "-i", image]
    video_opts = ["-c:v", "libx264", "-preset", render.preset, "-tune", "stillimage",
                  "-crf", str(render.crf), "-pix_fmt", "yuv420p"]
    tail = ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats"]
    encode_audio = ["-c:a", "aac", "-b:a", render.audio_bitrate]

    if intro is None and outro is None and render.loudnorm:
        cmd = head + ["-i", main.path, "-filter_complex", f"{video_chain};[1:a]{LOUDNORM_FILTER}[a]",
                      "-map", "[v]", "-map", "[a]"] + video_opts + encode_audio + \
            ["-t", _num(main_duration)] + tail + [output]
        return RenderPlan(cmd, main_duration)

    if intro is None and outro is None:
        audio_opts = ["-c:a", "copy"] if (main.codec or "").lower() == "aac" else encode_audio
        cmd = head + ["-i", main.path, "-filter_complex", video_chain,
                      "-map", "[v]", "-map", "1:a"] + video_opts + audio_opts + \
            ["-t", _num(main_duration)] + tail + [output]
        return RenderPlan(cmd, main_duration)

    # (segment, role) in playback order
    ordered = ([(intro, "intro")] if intro else []) + [(main, "main")] + ([(outro, "outro")] if outro else [])
    chains, labels, inputs = [], [], []
    total = 0.0
    for index, (segment, role) in enumerate(ordered):
        stream = index + 1
        inputs += ["-i", segment.path]
        parts = [f"[{stream}:a]aformat=sample_rates=48000:channel_layouts=stereo"]
        full = _require_duration(segment, {"intro": "片頭", "main": "旁白", "outro": "片尾"}[role])
        length = _segment_length(role, full, music)
        if role == "intro" and music.intro_mode == "clip":
            parts.append(f"atrim=0:{_num(length)},asetpts=PTS-STARTPTS")
        if role == "intro" and music.intro_fade > 0:
            fade = min(float(music.intro_fade), length)
            parts.append(f"afade=t=out:st={_num(length - fade)}:d={_num(fade)}")
        if role == "outro" and music.outro_fade_in > 0:
            parts.append(f"afade=t=in:st=0:d={_num(music.outro_fade_in)}")
        if role != "main" and music.volume_db:
            parts.append(f"volume={_num(music.volume_db)}dB")
        is_last = index == len(ordered) - 1
        if not is_last and music.gap_seconds > 0:
            parts.append(f"apad=pad_dur={_num(music.gap_seconds)}")
            length += float(music.gap_seconds)
        total += length
        label = f"[a{index}]"
        chains.append(",".join(parts) + label)
        labels.append(label)

    audio_graph = ";".join(chains) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1"
    audio_graph += f"[cat];[cat]{LOUDNORM_FILTER}[a]" if render.loudnorm else "[a]"
    cmd = head + inputs + ["-filter_complex", video_chain + ";" + audio_graph,
                           "-map", "[v]", "-map", "[a]"] + video_opts + encode_audio + \
        ["-t", _num(total)] + tail + [output]
    return RenderPlan(cmd, round(total, 3))
