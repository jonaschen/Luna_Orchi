"""ChatGPT data export (zip with conversations.json) → Markdown files grouped by story line.

Pure parts (linear_turns, classify_text, render_markdown, safe_filename) have no I/O. `export` reads the zip
and writes into the output folder only: one .md per conversation, attachments, and 00_索引.md.
Re-running is safe: files the user has edited since the last run are never overwritten
(a manifest .chatgpt_export.json remembers what was written).

Keyword rules come from the caller (a local JSON file next to the output), never from this repo:
{"森林線": ["關鍵字", ...], ..., "其他故事": ["故事", ...]} — the LAST group is the generic fallback,
used only when no other group matches.
"""
import datetime
import hashlib
import json
import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

MANIFEST = ".chatgpt_export.json"
DEFAULT_DIRNAME = "ChatGPT_舊資料"
RULES_FILE = "分類關鍵字.json"
INDEX = "00_索引.md"
UNMATCHED = "未分類"
_VISIBLE_TYPES = ("text", "multimodal_text")
_CONV_FILE_RE = re.compile(r"(^|/)conversations(-\d+)?\.json$")
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass
class Turn:
    role: str
    text: str
    attachments: List[str] = field(default_factory=list)
    attachment_ids: List[Tuple[str, str]] = field(default_factory=list)


# ---- pure -----------------------------------------------------------------
def _leaf(mapping: dict) -> Optional[str]:
    leaves = [nid for nid, n in mapping.items() if not n.get("children")]
    if not leaves:
        return None
    order = {nid: i for i, nid in enumerate(mapping)}
    return max(leaves, key=lambda nid: (((mapping[nid].get("message") or {}).get("create_time") or 0), order[nid]))


def _part_text(part) -> str:
    if isinstance(part, str):
        return part
    if isinstance(part, dict):
        kind = part.get("content_type", "")
        if "image" in kind:
            return "〔圖片〕"
        if "audio" in kind:
            return "〔語音〕"
        return part.get("text", "") or ""
    return ""


def linear_turns(conv: dict) -> List[Turn]:
    """The branch the user last saw (current_node → root), visible user/assistant text only."""
    mapping = conv.get("mapping") or {}
    nid = conv.get("current_node") if conv.get("current_node") in mapping else _leaf(mapping)
    chain, seen = [], set()
    while nid and nid in mapping and nid not in seen:
        seen.add(nid)
        chain.append(mapping[nid])
        nid = mapping[nid].get("parent")
    turns: List[Turn] = []
    for n in reversed(chain):
        msg = n.get("message") or {}
        role = (msg.get("author") or {}).get("role")
        content = msg.get("content") or {}
        meta = msg.get("metadata") or {}
        if role not in ("user", "assistant") or content.get("content_type") not in _VISIBLE_TYPES:
            continue
        if meta.get("is_visually_hidden_from_conversation") or msg.get("recipient") not in (None, "all"):
            continue
        text = "\n\n".join(t for t in (_part_text(p).strip() for p in content.get("parts") or []) if t)
        atts = [a for a in meta.get("attachments") or [] if isinstance(a, dict)]
        names = [a.get("name") or a.get("id", "") for a in atts]
        ids = [(a.get("id", ""), a.get("name") or a.get("id", "")) for a in atts if a.get("id")]
        if not text and not names:
            continue
        if turns and turns[-1].role == role:  # one assistant reply split over several nodes
            prev = turns[-1]
            prev.text = "\n\n".join(t for t in (prev.text, text) if t)
            prev.attachments += names
            prev.attachment_ids += ids
        else:
            turns.append(Turn(role, text, names, ids))
    return turns


def classify_text(text: str, rules: Dict[str, List[str]]) -> Tuple[Optional[str], List[str]]:
    """(line, matched keywords). Most keyword occurrences wins; the last group only as a fallback."""
    low = text.lower()
    groups = list(rules.items())
    scores, hits = {}, []
    for line, words in groups:
        count = 0
        for w in words:
            n = low.count(w.lower()) if w else 0
            if n:
                count += n
                if w not in hits:
                    hits.append(w)
        scores[line] = count
    specific = [(scores[line], -i, line) for i, (line, _) in enumerate(groups[:-1]) if scores[line]]
    if specific:
        return max(specific)[2], hits
    if groups and scores[groups[-1][0]]:
        return groups[-1][0], hits
    return None, []


def _when(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def _component(text: str, limit: int = 80) -> str:
    text = _BAD_CHARS.sub("_", text or "").strip(" .")
    return text[:limit].rstrip(" .") or "未命名"


def safe_filename(conv: dict) -> str:
    date = _when(conv.get("create_time"))[:10] or "0000-00-00"
    return f"{date}_{_component(conv.get('title') or '未命名對話')}.md"


def render_markdown(conv: dict, turns: List[Turn], line: Optional[str], hits: List[str]) -> str:
    out = [f"# {conv.get('title') or '未命名對話'}", ""]
    out.append(f"- 建立：{_when(conv.get('create_time'))}")
    if conv.get("update_time"):
        out.append(f"- 更新：{_when(conv.get('update_time'))}")
    out.append(f"- 分類：{line or UNMATCHED}" + (f"（關鍵字：{'、'.join(hits)}）" if hits else ""))
    out.append(f"- 來源：ChatGPT 對話 {conv.get('conversation_id') or conv.get('id') or ''}".rstrip())
    out += ["", "---", ""]
    for t in turns:
        out += ["### 🧑 我" if t.role == "user" else "### 🤖 ChatGPT", ""]
        if t.text:
            out += [t.text, ""]
        if t.attachments:
            out += [f"📎 附件：{'、'.join(t.attachments)}", ""]
    return "\n".join(out).rstrip("\n") + "\n"


# ---- I/O ------------------------------------------------------------------
def _sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _safe_member(name: str) -> bool:
    norm = name.replace("\\", "/")
    return not norm.startswith("/") and ".." not in norm.split("/") and not norm.endswith("/")


def _load_conversations(z: zipfile.ZipFile) -> List[dict]:
    convs = []
    for name in sorted(n for n in z.namelist() if _CONV_FILE_RE.search(n) and _safe_member(n)):
        data = json.loads(z.read(name).decode("utf-8"))
        convs.extend(data if isinstance(data, list) else data.get("conversations", []))
    if not convs:
        raise ValueError("zip 裡找不到 conversations.json（請確認是 ChatGPT「匯出資料」寄來的檔案）")
    return convs


def _find_attachment(members: List[str], file_id: str) -> Optional[str]:
    for name in members:
        base = name.rsplit("/", 1)[-1]
        if base == file_id or (base.startswith(file_id) and base[len(file_id)] in "-._"):
            return name
    return None


def _write(path: str, text: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def export(zip_path: str, out_dir: str, rules: Dict[str, List[str]], include_unmatched: bool = False) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    manifest_path = os.path.join(out_dir, MANIFEST)
    try:
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        manifest = {}
    paths = manifest.setdefault("paths", {})    # conversation id → rel path
    hashes = manifest.setdefault("hashes", {})  # rel path → sha1 of what we wrote
    report = {"total": 0, "exported": 0, "skipped": 0, "new": 0, "updated": 0, "unchanged": 0,
              "kept_edited": 0, "attachments": 0, "attachments_missing": 0, "by_line": {}}
    rows = []
    with zipfile.ZipFile(zip_path) as z:
        members = [n for n in z.namelist() if _safe_member(n)]
        convs = _load_conversations(z)
        taken = set(paths.values())
        for conv in convs:
            report["total"] += 1
            turns = linear_turns(conv)
            title = conv.get("title") or ""
            line, hits = classify_text(title + "\n" + "\n".join(t.text for t in turns), rules)
            if line is None and not include_unmatched:
                report["skipped"] += 1
                continue
            folder = _component(line or UNMATCHED)
            cid = conv.get("conversation_id") or conv.get("id") or f"{title}-{conv.get('create_time')}"
            rel = paths.get(cid)
            if rel is None:
                stem = safe_filename(conv)[:-3]
                rel, n = f"{folder}/{stem}.md", 2
                while rel in taken:
                    rel, n = f"{folder}/{stem}_{n}.md", n + 1
                paths[cid] = rel
                taken.add(rel)
            path = os.path.join(out_dir, *rel.split("/"))
            text = render_markdown(conv, turns, line, hits)
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    current = f.read()
                if current == text:
                    report["unchanged"] += 1
                elif _sha(current) != hashes.get(rel):
                    report["kept_edited"] += 1  # the user changed it: never overwrite
                else:
                    _write(path, text)
                    hashes[rel] = _sha(text)
                    report["updated"] += 1
            else:
                _write(path, text)
                hashes[rel] = _sha(text)
                report["new"] += 1
            stem = rel.rsplit("/", 1)[-1][:-3]
            for turn in turns:
                for file_id, name in turn.attachment_ids:
                    member = _find_attachment(members, file_id)
                    if member is None:
                        report["attachments_missing"] += 1
                        continue
                    target = os.path.join(out_dir, folder, "附件", stem, _component(name, 120))
                    if not os.path.exists(target):
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with z.open(member) as src, open(target, "wb") as dst:
                            dst.write(src.read())
                    report["attachments"] += 1
            report["exported"] += 1
            report["by_line"][line or UNMATCHED] = report["by_line"].get(line or UNMATCHED, 0) + 1
            rows.append((line or UNMATCHED, _when(conv.get("create_time")), title or "未命名對話", len(turns), hits, rel))
    _write(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=1))
    _write(os.path.join(out_dir, INDEX), render_index(rows, report))
    return report


def render_index(rows, report) -> str:
    out = ["# ChatGPT 舊資料索引", "",
           f"共 {report['total']} 個對話，整理 {report['exported']} 個，略過 {report['skipped']} 個（與故事無關）。", ""]
    for line in sorted({r[0] for r in rows}, key=lambda l: (l == UNMATCHED, l)):
        items = sorted((r for r in rows if r[0] == line), key=lambda r: r[1])
        out += [f"## {line}（{len(items)}）", "", "| 日期 | 標題 | 來回 | 關鍵字 |", "|---|---|---|---|"]
        for _, when, title, n, hits, rel in items:
            safe_title = title.replace("|", "｜").replace("[", "［").replace("]", "］")
            out.append(f"| {when[:10]} | [{safe_title}](<{rel}>) | {n} | {'、'.join(hits[:5])} |")
        out.append("")
    return "\n".join(out)
