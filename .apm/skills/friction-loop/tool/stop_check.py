#!/usr/bin/env python3
"""End-of-task hook for Claude Code, Codex, GitHub Copilot and Cursor: ask once per session for friction notes.

Agents rarely file friction notes unprompted: in a test, 0 of 9 runs did until a Stop hook asked once.
This hook asks once, at the end of a session in which the agent changed something and did not already file a
note. It never asks twice in a session, and it allows the stop on any error.

  stop_check.py --harness claude-code   Claude Code `Stop`        -> {"decision": "block", "reason": ...}
  stop_check.py --harness codex         Codex `Stop`              -> {"decision": "block", "reason": ...}
  stop_check.py --harness copilot       Copilot CLI `agentStop`   -> {"decision": "block", "reason": ...}
  stop_check.py --harness cursor        Cursor `stop`             -> {"followup_message": ...}

"Changed something" is read from the transcript where the harness gives one (an edit or shell tool call, a
commit), or else from `git status` in the working directory. "Already filed" is any mention of fbl-friction
or a `Friction[` commit trailer in the transcript. Installed by install.py; the per-harness config files are
local and excluded from git. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REASON = ("Friction check (see AGENTS.md, Friction reporting): before finishing, think about what blocked or slowed "
          "you in this task (setup, tests, docs, unclear rules). File one note per root cause with "
          "./.fbl/bin/fbl-friction --origin <origin> \"<one line>\". If nothing did, say \"No friction\" and stop.")

# Tool names that change files or run commands, across harnesses (Claude Code, Codex, Copilot, Cursor).
CHANGING = re.compile(r'"(?:name|tool_name|toolName|tool)"\s*:\s*"(?:Edit|Write|MultiEdit|NotebookEdit|Bash|shell|'
                      r'exec_command|local_shell|apply_patch|bash|powershell|edit|create|write|str_replace_editor|'
                      r'edit_file|run_terminal_cmd|search_replace|write_file)"')
FILED = re.compile(r"fbl-friction|Friction\[")


def field(data: dict, *names: str):
    for name in names:
        if data.get(name) not in (None, ""):
            return data[name]
    return None


def read_transcript(path: object) -> str | None:
    if not path:
        return None
    try:
        return Path(str(path)).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def tree_changed(cwd: object) -> bool:
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=str(cwd) if cwd else None,
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and bool(out.stdout.strip())


def decide(data: dict, harness: str, marker_dir: Path) -> dict | None:
    if data.get("stop_hook_active") or data.get("loop_count"):
        return None
    if harness == "cursor" and data.get("status") not in (None, "completed"):
        return None
    session = "".join(c for c in str(field(data, "session_id", "sessionId", "conversation_id") or "") if c.isalnum() or c in "-_")[:80]
    marker = marker_dir / f"fbl-stop-{harness}-{session}" if session else None
    if marker and marker.exists():
        return None
    text = read_transcript(field(data, "transcript_path", "transcriptPath"))
    if text is not None and FILED.search(text):
        return None
    changed = bool(text and (CHANGING.search(text) or "git commit" in text)) or tree_changed(data.get("cwd"))
    if not changed:
        return None
    if marker:
        try:
            marker.touch()
        except OSError:
            pass
    if harness == "cursor":
        return {"followup_message": REASON}
    return {"decision": "block", "reason": REASON}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--harness", choices=["claude-code", "codex", "copilot", "cursor"], default="claude-code")
    try:
        args = ap.parse_args(argv)
        data = json.load(sys.stdin)
        out = decide(data if isinstance(data, dict) else {}, args.harness, Path(tempfile.gettempdir()))
    except (Exception, SystemExit):  # never stop an agent from finishing because of this hook
        return 0
    if out:
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
