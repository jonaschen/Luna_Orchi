"""Pure filename parsing: episode keys (part + episode number) and display titles.

No I/O here — everything is unit-tested in tests/test_naming.py.
"""
import os
import re
from functools import total_ordering
from dataclasses import dataclass
from typing import Optional

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
_ROMAN = {"I": 1, "V": 5, "X": 10}

_CN_NUM = "零一二兩三四五六七八九十"
_PART_RE = re.compile(r"(?<![A-Za-z])par(?:t)?[\s_\-]*(\d{1,2}|[ivx]{1,4})(?![A-Za-z0-9])", re.I)
_CN_PART_RE = re.compile(rf"第([\d{_CN_NUM}]{{1,3}})部")
# ".5" side episodes (EP01.5) get their own key (half=True); group 2 captures the ".5"
_EP_RE = re.compile(r"(?<![A-Za-z])ep(?:isode)?[\s_\-.]*(\d{1,3})(\.5(?!\d))?(?!\d)", re.I)
_CN_EP_RE = re.compile(rf"第([\d{_CN_NUM}]{{1,3}})集")
_TRIM = " \t_-—–:：.、　|｜·・"


def chinese_to_int(text: str) -> Optional[int]:
    if text.isdigit():
        return int(text)
    if "十" in text:
        tens, _, ones = text.partition("十")
        value = (_CN_DIGITS.get(tens, 0) if tens else 1) * 10
        return value + (_CN_DIGITS.get(ones, 0) if ones else 0)
    if len(text) == 1 and text in _CN_DIGITS:
        return _CN_DIGITS[text]
    return None


def roman_to_int(text: str) -> Optional[int]:
    text = text.upper()
    if not text or any(c not in _ROMAN for c in text):
        return None
    total = 0
    for i, c in enumerate(text):
        value = _ROMAN[c]
        if i + 1 < len(text) and _ROMAN[text[i + 1]] > value:
            total -= value
        else:
            total += value
    return total


@total_ordering
@dataclass(frozen=True)
class EpisodeKey:
    part: Optional[int]
    ep: int
    half: bool = False  # ".5" side episode, e.g. EP02.5

    def _sort_tuple(self):
        return (self.part or 0, self.ep, self.half)

    def __lt__(self, other):
        return self._sort_tuple() < other._sort_tuple()

    @property
    def label(self) -> str:
        return f"EP{self.ep:02d}" + (".5" if self.half else "")

    @property
    def display(self) -> str:
        """Filename-friendly label that keeps the part, e.g. 'Part2 EP05'."""
        return f"Part{self.part} {self.label}" if self.part else self.label

    def same_episode(self, other: "EpisodeKey") -> bool:
        """Loose match: same episode number and the parts don't contradict each other."""
        return (other.ep, other.half) == (self.ep, self.half) and \
            (other.part is None or self.part is None or other.part == self.part)

    @property
    def id(self) -> str:
        return f"P{self.part}-{self.label}" if self.part else self.label

    @classmethod
    def from_id(cls, key_id: str) -> Optional["EpisodeKey"]:
        m = re.fullmatch(r"(?:P(\d+)-)?EP(\d+)(\.5)?", key_id or "")
        if not m:
            return None
        return cls(int(m.group(1)) if m.group(1) else None, int(m.group(2)), bool(m.group(3)))


@dataclass(frozen=True)
class NameInfo:
    filename: str
    stem: str
    ext: str
    key: Optional[EpisodeKey]
    title: str
    title_after_episode: bool = False  # False: title fell back to the text before the EP marker


def _clean_title(text: str) -> str:
    text = re.sub(r"_+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(_TRIM)


def _find_part(stem: str) -> Optional[int]:
    m = _CN_PART_RE.search(stem)
    if m:
        return chinese_to_int(m.group(1))
    m = _PART_RE.search(stem)
    if m:
        raw = m.group(1)
        return int(raw) if raw.isdigit() else roman_to_int(raw)
    return None


def parse_name(filename: str) -> NameInfo:
    base = os.path.basename(filename)
    stem, ext = os.path.splitext(base)
    return _parse(base, stem, ext.lower())


def parse_text(text: str) -> NameInfo:
    """Like parse_name for free text such as a Markdown heading (no path or extension handling)."""
    return _parse(text, text, "")


def episode_span(text: str):
    """(start, end) of the episode marker in text, or None."""
    m = _EP_RE.search(text) or _CN_EP_RE.search(text)
    return m.span() if m else None


def _parse(base: str, stem: str, ext: str) -> NameInfo:
    ep_match = _EP_RE.search(stem)
    ep_value = int(ep_match.group(1)) if ep_match else None
    half = bool(ep_match and ep_match.group(2))
    if ep_match is None:
        ep_match = _CN_EP_RE.search(stem)
        ep_value = chinese_to_int(ep_match.group(1)) if ep_match else None

    if ep_match is None or ep_value is None:
        return NameInfo(base, stem, ext, None, _clean_title(stem))

    key = EpisodeKey(_find_part(stem), ep_value, half)
    title = _clean_title(stem[ep_match.end():])
    if title:
        return NameInfo(base, stem, ext, key, title, True)
    before = _PART_RE.sub("", stem[:ep_match.start()])
    before = _CN_PART_RE.sub("", before)
    before = re.sub(r"(?i)^\s*new\b", "", before)
    return NameInfo(base, stem, ext, key, _clean_title(before))
