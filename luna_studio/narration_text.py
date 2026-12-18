"""Markdown episode script → clean text for narration (NotebookLM paste, TTS providers). Pure, no I/O.

Removes what listeners should not hear: author notes (continuity/canon ledgers, review snapshots, release
and revision notes, cross-line references), the opening guide (characters, geography) unless asked,
title-block taglines and metadata quotes, tables, rules, comments and Markdown symbols.
The recap ("前情提要 / Story so far") is kept by default — it makes a natural opening.
"""
import re

from .scripts import parse_script_meta

_NOTE_RE = re.compile(r"(?i)continuity|ledger|canon|cross-line|council review|release|封存|編輯|附錄|修訂|審查|正典|"
                      r"接口|setting confirmation|vocabulary|單字|revision|relationship state|狀態核對|製作|備註|"
                      r"next episode|episode conditions|appendix|consistency check|worldbuilding|連續性|校稿|作者")
_GUIDE_RE = re.compile(r"(?i)before the story|角色|登場|人物|\bcharacters?\b|roster|we follow|geograph|地理|海域位置|"
                       r"across the boundary|導覽|people and places")
_RECAP_RE = re.compile(r"(?i)前情提要|story so far|previously")
_STRUCT_RE = re.compile(r"(?i)^(?:\W*\s*)?(chapter text|正文)$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_RULE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_META_QUOTE_RE = re.compile(r"^\s*(?:\*\*[^*]{1,40}\*\*\s*[:：]?|【)")
_NUMBERING_RE = re.compile(r"^\d+(?:\.\d+)*\s*[—–\-:：.]?\s*")
_ITALIC_LINE_RE = re.compile(r"^\s*[*_]([^*_].*?)[*_]\s*$")


def _inline(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = re.sub(r"(?<!\*)\*(?![\s*])([^*\n]+?)(?<![\s*])\*(?!\*)", r"\1", text)  # *italic*, also between CJK
    return text.strip()


def heading_kind(text: str):
    if _RECAP_RE.search(text):
        return "recap"
    if _STRUCT_RE.match(text.strip()):
        return "structural"
    if _NOTE_RE.search(text):
        return "note"
    if _GUIDE_RE.search(text):
        return "guide"
    return None


def _title_line(markdown: str) -> str:
    meta = parse_script_meta(markdown)
    title = _inline(meta["title"])
    episode = _inline(meta["episode_title"])
    if title and episode and episode not in title:
        return f"{title}　{episode}"
    return title


def _blocks(markdown: str, skip_guide: bool = True, keep_recap: bool = True) -> list:
    """(kind, line) pairs, kind in title/heading/text/blank."""
    markdown = re.sub(r"<!--.*?-->", "", markdown.lstrip("\ufeff"), flags=re.S)
    out = []
    title = _title_line(markdown)
    if title:
        out += [("title", title), ("blank", "")]
    in_title_block = True  # headings/taglines/metadata at the top (and after any H1) are not read
    skip_level = None      # skipping a note/guide section until a heading of this level or higher
    skip_reason = None
    body_started = False   # once story text was emitted, a rule no longer ends a skipped note section
    for raw in markdown.splitlines():
        line = raw.rstrip()
        m = _HEADING_RE.match(line)
        if m:
            level, text = len(m.group(1)), m.group(2)
            kind = heading_kind(_inline(text))
            if skip_level is not None and level > skip_level and not (
                    kind == "recap" and keep_recap and skip_reason == "guide"):
                continue
            skip_level = skip_reason = None
            if level == 1:
                in_title_block = True
                continue
            if kind in ("note", "guide", "recap"):
                in_title_block = False
                if kind == "note" or (kind == "guide" and skip_guide) or (kind == "recap" and not keep_recap):
                    skip_level, skip_reason = level, kind
                continue
            if kind == "structural":
                in_title_block = False
                continue
            if in_title_block:
                continue
            heading = _NUMBERING_RE.sub("", _inline(text)).strip()
            if heading:
                out += [("blank", ""), ("heading", heading), ("blank", "")]
                body_started = True
            continue
        stripped = line.strip()
        if skip_level is not None:
            # Some scripts put the story right after a leading note section, separated only by a rule.
            if _RULE_RE.match(stripped) and skip_reason == "note" and not body_started:
                skip_level = skip_reason = None
                in_title_block = False
            continue
        if not stripped:
            out.append(("blank", ""))
            continue
        if _RULE_RE.match(stripped) or stripped.startswith("|"):
            continue
        if stripped.startswith(">"):
            inner = stripped.lstrip(">").strip()
            if in_title_block or not inner or _META_QUOTE_RE.match(inner):
                continue
            out.append(("text", _inline(inner)))
            continue
        if in_title_block and _ITALIC_LINE_RE.match(stripped):
            continue
        in_title_block = False
        stripped = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", stripped)
        text = _inline(stripped)
        if text:
            out.append(("text", text))
            body_started = True
    return out


def clean_script_for_narration(markdown: str, skip_guide: bool = True, keep_recap: bool = True) -> str:
    lines = [line for _, line in _blocks(markdown, skip_guide, keep_recap)]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text + "\n" if text else ""


_SENTENCE_END = "。！？!?.」』”\""


def synopsis(markdown: str, limit: int = 200) -> str:
    """The opening story text (recap first, if any), cut at a sentence end within `limit` characters."""
    parts, size = [], 0
    for kind, line in _blocks(markdown):
        if kind != "text":
            continue
        parts.append(line)
        size += len(line)
        if size >= limit:
            break
    text = " ".join(parts).strip()
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(ch) for ch in _SENTENCE_END)
    return head[:cut + 1] if cut > 0 else head.rstrip() + "…"
