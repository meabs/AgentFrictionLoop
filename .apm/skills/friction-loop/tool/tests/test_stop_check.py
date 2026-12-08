from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL))
import stop_check  # noqa: E402

INSTALL = TOOL.parent / "install.py"


def transcript(tmp_path: Path, *tools: tuple[str, str]) -> str:
    path = tmp_path / "t.jsonl"
    lines = [json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": n, "input": {"command": c}}]}}) for n, c in tools]
    path.write_text("\n".join(lines) + "\n")
    return str(path)


def test_blocks_once_after_a_change_without_a_note(tmp_path: Path):
    data = {"session_id": "s1", "transcript_path": transcript(tmp_path, ("Edit", ""))}
    first = stop_check.decide(data, "claude-code", tmp_path)
    assert first and first["decision"] == "block" and "fbl-friction" in first["reason"]
    assert stop_check.decide(data, "claude-code", tmp_path) is None  # never twice in a session
    assert stop_check.decide({**data, "session_id": "s2", "stop_hook_active": True}, "claude-code", tmp_path) is None


def test_allows_when_nothing_changed_or_a_note_was_filed(tmp_path: Path):
    assert stop_check.decide({"session_id": "a", "cwd": str(tmp_path), "transcript_path": transcript(tmp_path, ("Read", ""))}, "claude-code", tmp_path) is None
    filed = transcript(tmp_path, ("Edit", ""), ("Bash", "./.fbl/bin/fbl-friction --origin verification 'x'"))
    assert stop_check.decide({"session_id": "b", "transcript_path": filed}, "claude-code", tmp_path) is None
    assert stop_check.decide({"session_id": "c", "cwd": str(tmp_path), "transcript_path": str(tmp_path / "missing")}, "claude-code", tmp_path) is None


def test_each_harness_gets_its_own_input_and_output_shape(tmp_path: Path):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "changed.txt").write_text("x")  # no transcript: a dirty tree counts as a change
    codex = stop_check.decide({"session_id": "x1", "cwd": str(repo), "stop_hook_active": False}, "codex", tmp_path)
    assert codex == {"decision": "block", "reason": stop_check.REASON}
    copilot = stop_check.decide({"sessionId": "x2", "cwd": str(repo), "transcriptPath": None, "stop_hook_active": False}, "copilot", tmp_path)
    assert copilot and copilot["decision"] == "block"
    cursor = stop_check.decide({"conversation_id": "x3", "status": "completed", "loop_count": 0, "cwd": str(repo)}, "cursor", tmp_path)
    assert cursor == {"followup_message": stop_check.REASON}
    assert stop_check.decide({"conversation_id": "x4", "status": "completed", "loop_count": 1, "cwd": str(repo)}, "cursor", tmp_path) is None
    assert stop_check.decide({"conversation_id": "x5", "status": "aborted", "loop_count": 0, "cwd": str(repo)}, "cursor", tmp_path) is None
    assert stop_check.decide({"conversation_id": "x3", "status": "completed", "loop_count": 0, "cwd": str(repo)}, "cursor", tmp_path) is None
    clean = tmp_path / "clean"
    clean.mkdir()
    subprocess.run(["git", "init", "-q", str(clean)], check=True)
    assert stop_check.decide({"session_id": "x6", "cwd": str(clean)}, "codex", tmp_path) is None
    codex_transcript = tmp_path / "rollout.jsonl"
    codex_transcript.write_text(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": "apply_patch"}}) + "\n")
    assert stop_check.decide({"session_id": "x7", "cwd": str(clean), "transcript_path": str(codex_transcript)}, "codex", tmp_path)


def test_hook_never_fails_on_bad_input():
    out = subprocess.run([sys.executable, str(TOOL / "stop_check.py")], input="not json", capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout == ""


def project(tmp_path: Path) -> Path:
    path = tmp_path / "proj"
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def install(path: Path, tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(INSTALL), "--repo", str(path), "--domain", "t", "--home", str(tmp_path / "home"), *extra], capture_output=True, text=True)


def stop_hooks(path: Path) -> list:
    return json.loads((path / ".claude/settings.local.json").read_text()).get("hooks", {}).get("Stop", [])


def test_installer_adds_one_stop_hook_and_uninstall_removes_it(tmp_path: Path):
    path = project(tmp_path)
    assert install(path, tmp_path).returncode == 0
    assert install(path, tmp_path).returncode == 0
    hooks = stop_hooks(path)
    assert len(hooks) == 1 and "stop_check.py" in hooks[0]["hooks"][0]["command"] and "--harness claude-code" in hooks[0]["hooks"][0]["command"]
    cursor = json.loads((path / ".cursor/hooks.json").read_text())["hooks"]["stop"]
    assert len(cursor) == 1 and cursor[0]["loop_limit"] == 1 and "--harness cursor" in cursor[0]["command"]
    copilot = json.loads((path / ".github/hooks/fbl-commands.json").read_text())["hooks"]["agentStop"]
    assert len(copilot) == 1 and "--harness copilot" in copilot[0]["bash"]
    codex = json.loads((path / ".codex/hooks.json").read_text())["hooks"]["Stop"]
    assert len(codex) == 1 and "--harness codex" in codex[0]["hooks"][0]["command"]
    assert ".codex/hooks.json" in (path / ".git/info/exclude").read_text()
    assert (tmp_path / "home" / "stop_check.py").exists()
    subprocess.run([sys.executable, str(INSTALL), "--repo", str(path), "--uninstall"], capture_output=True, text=True, check=True)
    settings = path / ".claude/settings.local.json"
    assert not settings.exists() or not stop_hooks(path)
    assert not (path / ".codex/hooks.json").exists()
    assert not (path / ".cursor/hooks.json").exists() or "stop" not in json.loads((path / ".cursor/hooks.json").read_text()).get("hooks", {})


def test_no_stop_hook_flag(tmp_path: Path):
    path = project(tmp_path)
    assert install(path, tmp_path, "--no-stop-hook").returncode == 0
    assert stop_hooks(path) == []
    assert not (path / ".codex/hooks.json").exists()
    assert "agentStop" not in json.loads((path / ".github/hooks/fbl-commands.json").read_text())["hooks"]
