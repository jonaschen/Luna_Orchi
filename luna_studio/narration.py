"""Narration providers: how a story script becomes an audio file.

Open/Closed: new ways of producing narration are added as providers (or, with no code at
all, as a configured command), without touching rendering or publishing.

Built-ins:
  notebooklm      manual — the pipeline pauses and tells you to use NotebookLM, then import
  command:<name>  any local TTS CLI from settings["narration_commands"][name]:
                  {"name": "顯示名稱", "argv": ["tts", "--in", "{script}", "--out", "{output}"], "ext": ".m4a"}
                  placeholders: {script} {output} {title} {ep} {series} {text_file}
                  {plain_text_file} (clean narration text: no author notes, guide or Markdown)
"""
import collections
import os
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from typing import Callable, Dict, List

from .importer import build_import_name
from .narration_text import clean_script_for_narration

_PLACEHOLDERS = ("script", "output", "title", "ep", "series", "text_file", "plain_text_file")


class NeedsManualStep(Exception):
    """Raised by providers that require the user to do something by hand."""


@dataclass
class NarrationRequest:
    script_path: str
    ep_label: str
    title: str
    output_dir: str
    series: str = ""


class ManualProvider:
    id = "notebooklm"
    name = "NotebookLM（手動）"
    automatic = False

    def generate(self, request: NarrationRequest, check_cancel: Callable[[], None]) -> str:
        raise NeedsManualStep(
            f"{request.ep_label}《{request.title}》需要旁白：到「1. 稿件 → NotebookLM」送出稿件產生語音摘要，"
            f"下載後在「2. 匯入下載」以集數 {request.ep_label} 匯入，再重新執行。")


class CommandProvider:
    automatic = True

    def __init__(self, key: str, config: dict):
        argv = config.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("narration command 的 argv 必須是字串陣列（不支援 shell 字串）")
        if not any("{output}" in a for a in argv):
            raise ValueError("narration command 的 argv 必須包含 {output}")
        ext = config.get("ext", ".m4a")
        if not ext.startswith(".") or "/" in ext:
            raise ValueError("ext 格式錯誤")
        self.id = f"command:{key}"
        self.name = config.get("name") or key
        self.argv, self.ext = argv, ext
        self.timeout = float(config.get("timeout", 3600))

    def _format(self, values: dict) -> List[str]:
        out = []
        for arg in self.argv:
            for key in _PLACEHOLDERS:
                arg = arg.replace("{" + key + "}", values.get(key, ""))
            out.append(arg)
        return out

    def generate(self, request: NarrationRequest, check_cancel: Callable[[], None]) -> str:
        name = build_import_name(request.ep_label, request.title, self.ext)
        output = os.path.join(request.output_dir, name)
        if os.path.exists(output):
            raise ValueError(f"旁白檔已存在：{name}")
        partial = output + ".partial" + self.ext
        with open(request.script_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as tf:
            tf.write(text)
            text_file = tf.name
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as tf:
            tf.write(clean_script_for_narration(text))
            plain_text_file = tf.name
        values = {"script": request.script_path, "output": partial, "title": request.title,
                  "ep": request.ep_label, "series": request.series, "text_file": text_file,
                  "plain_text_file": plain_text_file}
        stderr_tail = collections.deque(maxlen=20)
        try:
            proc = subprocess.Popen(self._format(values), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    text=True, errors="replace")
            drain = threading.Thread(target=lambda: [stderr_tail.append(l) for l in proc.stderr], daemon=True)
            drain.start()
            waited = 0.0
            while proc.poll() is None:
                try:
                    check_cancel()
                except BaseException:
                    proc.terminate()
                    raise
                if waited > self.timeout:
                    proc.kill()
                    raise RuntimeError(f"{self.name} 逾時")
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    waited += 0.5
            drain.join(timeout=5)
            proc.stderr.close()
            if proc.returncode != 0 or not os.path.isfile(partial) or os.path.getsize(partial) == 0:
                raise RuntimeError(f"{self.name} 失敗（代碼 {proc.returncode}）：" +
                                   " ".join(l.strip() for l in list(stderr_tail)[-4:]))
            os.replace(partial, output)
            return output
        finally:
            os.unlink(text_file)
            os.unlink(plain_text_file)
            if os.path.exists(partial):
                os.remove(partial)


def available_providers(settings: dict) -> List[Dict]:
    out = [{"id": ManualProvider.id, "name": ManualProvider.name, "automatic": False}]
    for key, config in sorted((settings.get("narration_commands") or {}).items()):
        out.append({"id": f"command:{key}", "name": config.get("name") or key, "automatic": True})
    return out


def get_provider(provider_id: str, settings: dict):
    if provider_id in ("", None, ManualProvider.id):
        return ManualProvider()
    if provider_id.startswith("command:"):
        key = provider_id.split(":", 1)[1]
        config = (settings.get("narration_commands") or {}).get(key)
        if config is None:
            raise ValueError(f"找不到旁白產生方式：{provider_id}")
        return CommandProvider(key, config)
    raise ValueError(f"不支援的旁白產生方式：{provider_id}")
