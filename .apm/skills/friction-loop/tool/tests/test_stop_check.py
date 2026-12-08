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
    first = stop_check.decide(data, tmp_path)
    assert first and first["decision"] == "block" and "fbl-friction" in first["reason"]
    assert stop_check.decide(data, tmp_path) is None  # never twice in a session
    assert stop_check.decide({**data, "session_id": "s2", "stop_hook_active": True}, tmp_path) is None


def test_allows_when_nothing_changed_or_a_note_was_filed(tmp_path: Path):
    assert stop_check.decide({"session_id": "a", "transcript_path": transcript(tmp_path, ("Read", ""))}, tmp_path) is None
    filed = transcript(tmp_path, ("Edit", ""), ("Bash", "./.fbl/bin/fbl-friction --origin verification 'x'"))
    assert stop_check.decide({"session_id": "b", "transcript_path": filed}, tmp_path) is None
    assert stop_check.decide({"session_id": "c", "transcript_path": str(tmp_path / "missing")}, tmp_path) is None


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
    assert len(hooks) == 1 and "stop_check.py" in hooks[0]["hooks"][0]["command"]
    assert (tmp_path / "home" / "stop_check.py").exists()
    subprocess.run([sys.executable, str(INSTALL), "--repo", str(path), "--uninstall"], capture_output=True, text=True, check=True)
    settings = path / ".claude/settings.local.json"
    assert not settings.exists() or not stop_hooks(path)


def test_no_stop_hook_flag(tmp_path: Path):
    path = project(tmp_path)
    assert install(path, tmp_path, "--no-stop-hook").returncode == 0
    assert stop_hooks(path) == []
