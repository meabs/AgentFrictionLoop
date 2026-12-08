"""Turn friction notes about missing or conflicting knowledge into OKF interview follow-ups.

The okf-interview skill keeps open questions for a bundle in a follow-ups file next to it
(``knowledge/`` -> ``knowledge-followups.md``) and starts every interview update from that file.
This module appends one entry per friction note whose origin points at knowledge an engineer
holds (``conflicting-knowledge`` and ``task-context`` by default), linked to the concepts anchored
on the files the agent changed. Setup and verification notes are left to the report: a script
fixes those, not an interview.

It only writes the follow-ups file in the working tree, for a person to review and commit.
Each entry carries a ``fbl:<record>/<note>`` token, so running it again adds nothing twice.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

KNOWLEDGE_ORIGINS = ("conflicting-knowledge", "task-context")
_FM = re.compile(r"\A(?:﻿)?---\r?\n(.*?)\r?\n---[ \t]*\r?\n", re.S)
_ID = re.compile(r"\*\*F(\d{2,3})\*\*")
_TOKEN = re.compile(r"fbl:([^\s/]+)/([0-9a-f]{8})")


@dataclass(frozen=True)
class Concept:
    path: str  # bundle-relative, e.g. carrier/request-id-is-shipment-id.md
    title: str
    description: str
    anchors: tuple[str, ...]
    deprecated: bool


def _scalar(frontmatter: str, key: str) -> str:
    match = re.search(rf"(?m)^{re.escape(key)}:[ \t]*(.+)$", frontmatter)
    if not match:
        return ""
    value = match.group(1).strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1].replace('\\"', '"')
    return value


def _anchors(frontmatter: str) -> tuple[str, ...]:
    match = re.search(r"(?m)^x-okf-interview-anchors:[ \t]*(.*)$", frontmatter)
    if not match:
        return ()
    value = match.group(1).strip()
    if value.startswith("["):
        return tuple(item.strip().strip("'\"") for item in value.strip("[]").split(",") if item.strip())
    block = re.split(r"\n(?=\S)", frontmatter[match.end():], maxsplit=1)[0]
    return tuple(item.group(1).strip().strip("'\"") for item in re.finditer(r"(?m)^\s+-\s+(.*)$", block))


def load_concepts(bundle: Path) -> list[Concept]:
    concepts = []
    for path in sorted(bundle.rglob("*.md")):
        if path.name in {"index.md", "log.md"}:
            continue
        try:
            match = _FM.match(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if not match or not _scalar(match.group(1), "type"):
            continue
        frontmatter = match.group(1)
        concepts.append(Concept(path.relative_to(bundle).as_posix(), _scalar(frontmatter, "title") or path.stem, _scalar(frontmatter, "description"), _anchors(frontmatter), _scalar(frontmatter, "status") == "deprecated"))
    return concepts


def anchor_matches(anchor: str, path: str) -> bool:
    """Same rule as the skill's find_concepts.py: a file anchor matches that file, a directory anchor everything under it."""
    file_part = anchor.partition("#")[0].rstrip("/")
    return bool(file_part) and (path == file_part or path.startswith(file_part + "/"))


def concepts_for(paths: Iterable[str], concepts: list[Concept]) -> list[Concept]:
    paths = list(paths)
    return [concept for concept in concepts if not concept.deprecated and any(anchor_matches(anchor, path) for anchor in concept.anchors for path in paths)]


def followups_path(repo: Path, bundle: str) -> Path:
    """The skill's convention: a sibling file named after the bundle folder, at the repository root."""
    name = Path(bundle).name or "knowledge"
    return repo / f"{name}-followups.md"


def _note_key(item: dict[str, Any]) -> str:
    return hashlib.sha256(f"{item.get('origin')}\0{item.get('text', '')}".encode()).hexdigest()[:8]


def _one_line(text: str) -> str:
    return " ".join(str(text).split()).replace('"', "'")


def _code_paths(record: dict[str, Any], bundle: str) -> list[str]:
    paths = [item["path"] for item in record.get("changed_files", []) if item.get("status") != "D"]
    prefix = bundle.rstrip("/") + "/" if bundle else ""
    return [path for path in paths if not (prefix and path.startswith(prefix)) and not path.endswith("-followups.md")]


_STOP = {"what", "when", "with", "this", "that", "from", "have", "were", "which", "would", "could", "should", "about", "before", "after", "into", "there", "their", "they", "does", "gave", "read", "change", "changing", "agent", "rule", "rules", "code", "here", "only", "never", "always", "still", "task", "ticket", "notes", "note", "knowledge"}


def _words(text: str) -> set[str]:
    words = set()
    for word in re.findall(r"[a-z0-9_]+", text.lower().replace("-", " ")):
        if len(word) >= 4 and word not in _STOP:
            words.add(word[:-1] if word.endswith("s") and len(word) > 4 else word)
    return words


def rank_concepts(text: str, matched: list[Concept], limit: int = 2) -> list[Concept]:
    """The anchored concepts that share the most words with the note; none when nothing overlaps."""
    note = _words(text)
    scored = []
    for concept in matched:
        overlap = len(note & _words(f"{concept.title} {concept.description} {Path(concept.path).stem}"))
        if overlap:
            scored.append((-overlap, concept.path, concept))
    return [concept for _, _, concept in sorted(scored)[:limit]]


def build_entries(records: list[dict[str, Any]], concepts: list[Concept], existing: str, bundle: str, origins: Iterable[str] = KNOWLEDGE_ORIGINS) -> list[str]:
    """One entry per (origin, concept) group, so several agents tripping on the same gap make one question."""
    origins = set(origins)
    seen = {(m.group(1), m.group(2)) for m in _TOKEN.finditer(existing)}
    # The skill derives open/settled on read (followups.py status); only a hand-written "(done ...)" is ruled out here.
    open_ids = set(re.findall(r"\*\*(F\d{2,3})\*\*(?! \(done)", existing))
    all_ids = {f"F{m.group(1)}" for m in _ID.finditer(existing)}
    numbers = [int(m.group(1)) for m in _ID.finditer(existing)]
    next_number = max(numbers, default=0) + 1
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for record in records:
        for item in record.get("friction", []):
            if not isinstance(item, dict) or item.get("origin") not in origins:
                continue
            token = (record["record_id"], _note_key(item))
            if token in seen:
                continue
            logged = re.search(r"\(follow-up (F\d{2,3})\)", str(item.get("text", "")))
            if logged and logged.group(1) in all_ids:
                seen.add(token)  # the agent logged this gap on the spot with followups.py add
                continue
            seen.add(token)
            text = _one_line(item.get("text", ""))
            paths = _code_paths(record, bundle)
            ranked = rank_concepts(text, concepts_for(paths, concepts))
            where = next((a for c in ranked for a in c.anchors if any(anchor_matches(a, p) for p in paths)), None) or (paths[0] if paths else "(no files changed)")
            key = (item["origin"], ",".join(c.path for c in ranked) or where, where)
            group = groups.setdefault(key, {"origin": item["origin"], "where": where, "concepts": ranked, "texts": [], "tokens": [], "related": set()})
            group["texts"].append(text)
            group["tokens"].append(f"fbl:{token[0]}/{token[1]}")
            group["related"].update(ref for ref in re.findall(r"\bF\d{2,3}\b", text) if ref in open_ids)
    entries = []
    for group in groups.values():
        count = len(group["texts"])
        sample = group["texts"][0]
        who = "an agent" if count == 1 else f"{count} agents"
        if group["origin"] == "conflicting-knowledge":
            why = f"{who} found sources that disagree, e.g. \"{sample}\""
            ask = (f"Agents found that '{_one_line(group['concepts'][0].title)}' disagrees with another source. Which is right, and should the rule change?" if group["concepts"]
                   else "Agents found two sources that disagree here. Which is right, and where should the answer live?")
        else:
            why = f"{who} had to guess, e.g. \"{sample}\""
            ask = "Agents changing this had to guess what the note describes. What is the right answer, who decides it, and should it become a rule?"
        related = f" Related: {', '.join(sorted(group['related']))}." if group["related"] else ""
        concept = ", ".join(c.path for c in group["concepts"]) if group["concepts"] else "none yet"
        # One checkable question per distinct note, so the skill's followups.py can tell when a concept answers it.
        # The note is the agent's own words; the interview rewrites it as a precise question before asking.
        questions = "".join(f"\n  * Q: What should an agent changing `{group['where']}` have known instead of guessing this: \"{text}\"?" for text in dict.fromkeys(group["texts"]))
        entries.append(f"* **F{next_number:02d}** (open) - `{group['where']}`. Why it matters: {why}. Ask: \"{ask}\" Concept: {concept}.{related} Source: friction notes {' '.join(group['tokens'])}{questions}")
        next_number += 1
    return entries


def write(repo: Path, bundle: str, records: list[dict[str, Any]], *, origins: Iterable[str] = KNOWLEDGE_ORIGINS, dry_run: bool = False, out: Path | None = None) -> tuple[Path, list[str]]:
    path = out or followups_path(repo, bundle)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    entries = build_entries(records, load_concepts(repo / bundle), existing, bundle, origins)
    if entries and not dry_run:
        header = "" if existing else (
            f"# Knowledge follow-ups\n\nOpen questions for the `{bundle}/` bundle. Mark an entry done when a later session answers it and the concept is updated.\n"
        )
        body = existing if not existing or existing.endswith("\n") else existing + "\n"
        path.write_text(header + body + ("\n" if not existing else "") + "\n".join(entries) + "\n", encoding="utf-8")
    return path, entries
