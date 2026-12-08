#!/usr/bin/env python3
"""Claude Code Stop hook: ask once per session for friction notes, only after the agent changed something.

Agents rarely file friction notes unprompted: in a test, 0 of 9 runs did until a Stop hook asked once.
This hook blocks the first stop of a session in which the agent edited files or ran a command, and did not
already run fbl-friction, with one short reminder. It never blocks twice in a session (Claude Code's
`stop_hook_active` and a per-session marker file both guard that), and it allows the stop on any error.

Installed by install.py into .claude/settings.local.json (local only, excluded from git). `claude -p` reads
that file only when passed `--settings .claude/settings.local.json`.
Standard library only.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

CHANGING_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"}

REASON = ("Friction check (see AGENTS.md, Friction reporting): before finishing, think about what blocked or slowed "
          "you in this task (setup, tests, docs, unclear rules). File one note per root cause with "
          "./.fbl/bin/fbl-friction --origin <origin> \"<one line>\". If nothing did, say \"No friction\" and stop.")


def scan(transcript: str) -> tuple[bool, bool]:
    """Return (changed something, already ran fbl-friction) from a Claude Code JSONL transcript."""
    changed = ran = False
    try:
        with open(transcript, encoding="utf-8") as stream:
            for line in stream:
                if '"tool_use"' not in line:
                    continue
                if "fbl-friction" in line:
                    ran = True
                try:
                    content = json.loads(line).get("message", {}).get("content", [])
                except ValueError:
                    continue
                for part in content if isinstance(content, list) else []:
                    if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") in CHANGING_TOOLS:
                        changed = True
    except OSError:
        pass
    return changed, ran


def decide(data: dict, marker_dir: Path) -> dict | None:
    if data.get("stop_hook_active"):
        return None
    session = "".join(c for c in str(data.get("session_id", "")) if c.isalnum() or c in "-_")[:80]
    marker = marker_dir / f"fbl-stop-{session}" if session else None
    if marker and marker.exists():
        return None
    changed, ran = scan(str(data.get("transcript_path", "")))
    if not changed or ran:
        return None
    if marker:
        try:
            marker.touch()
        except OSError:
            pass
    return {"decision": "block", "reason": REASON}


def main() -> int:
    try:
        data = json.load(sys.stdin)
        out = decide(data if isinstance(data, dict) else {}, Path(tempfile.gettempdir()))
    except Exception:  # never stop an agent from finishing because of this hook
        return 0
    if out:
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
