"""Suggest which episode a NotebookLM / Gemini download belongs to. Pure, no I/O.

Order: an EP marker in the file name (certain) → the name matched against each script's file name and
title (English words / Chinese character pairs) → the episode the user copied last, if recent (a guess).
"""
import os
import re

from .naming import parse_name

ACTIVE_WINDOW = 3600.0          # seconds an "active" (last copied) episode stays the fallback
TITLE_THRESHOLD = 0.6           # share of the download name that must be found in a script
AMBIGUITY_MARGIN = 0.15         # best match must beat the runner-up by this much
ACTIVE_CONFIDENCE = 0.3
TITLE_CONFIDENCE_MAX = 0.9      # a title match is never as certain as an EP marker in the file name

_STOPWORDS = {"the", "a", "an", "of", "and", "to", "in", "on", "at", "for", "with", "is", "s", "story", "stories",
              "bedtime", "episode", "ep", "part", "storyboard", "overview", "concept", "cover", "audio",
              "image", "infographic", "copy", "final", "draft", "v"}
_CJK = re.compile(r"[㐀-鿿豈-﫿]+")
_COPY_SUFFIX = re.compile(r"\s*[(（]\d+[)）]\s*$")


def _stem(name: str) -> str:
    return _COPY_SUFFIX.sub("", os.path.splitext(name)[0])


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS and not w.isdigit()}


def _bigrams(text: str) -> set:
    grams = set()
    for run in _CJK.findall(text):
        grams.update(run[i:i + 2] for i in range(len(run) - 1))
    return grams


def similarity(query: str, target: str) -> float:
    """How much of `query` (a download name) appears in `target` (a script's name + title), 0..1."""
    scores = []
    q, t = _words(query), _words(target)
    if len(q) >= 2:
        scores.append(len(q & t) / len(q))
    q, t = _bigrams(query), _bigrams(target)
    if len(q) >= 2:
        scores.append(len(q & t) / len(q))
    return max(scores, default=0.0)


def _result(key, label, title, source, confidence):
    return {"key": key, "label": label, "title": title, "source": source, "confidence": round(confidence, 2)}


def _from_script(script, source, confidence):
    key = script["key"]
    return _result(key.id, key.display, script["title"], source, confidence)


def suggest_episode(name: str, scripts: list, active: dict = None, now: float = 0.0) -> dict:
    """scripts: [{rel, key: EpisodeKey, title}]; active: {rel, at} (last copied episode) or None."""
    info = parse_name(name)
    if info.key:
        script = next((s for s in scripts if s["key"].same_episode(info.key)), None)
        if script:
            return _from_script(script, "filename", 1.0)
        return _result(info.key.id, info.key.display, _COPY_SUFFIX.sub("", info.title), "filename", 1.0)

    stem = _stem(name)
    ranked = sorted(((similarity(stem, os.path.splitext(os.path.basename(s["rel"]))[0] + " " + s["title"]), i)
                     for i, s in enumerate(scripts)), reverse=True)
    if ranked and ranked[0][0] >= TITLE_THRESHOLD:
        runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
        if ranked[0][0] - runner_up >= AMBIGUITY_MARGIN:
            return _from_script(scripts[ranked[0][1]], "title", min(ranked[0][0], TITLE_CONFIDENCE_MAX))

    if active and now - float(active.get("at", 0)) <= ACTIVE_WINDOW:
        script = next((s for s in scripts if s["rel"] == active.get("rel")), None)
        if script:
            return _from_script(script, "active", ACTIVE_CONFIDENCE)

    return _result(None, "", stem.replace("_", " ").strip(), "none", 0.0)
