"""Friction notes about knowledge become follow-ups for the next OKF interview."""

from __future__ import annotations

from pathlib import Path

import review
from feedback_loop import okf_followups

ROOT_INDEX = '---\nokf_version: "0.3"\n---\n\n# Areas\n\n* [Carrier](carrier/index.md) - carrier rules\n'
RETRY = '---\ntype: Rule\ntitle: "Retry only unknown outcomes, with the same request id"\ndescription: "Read before adding retries or backoff to label booking."\nx-okf-interview-anchors: ["src/parcels/carrier.py#CarrierClient.create_label"]\n---\nBody.\n'
OWNER = '---\ntype: Known Unknown\ntitle: "Nobody knows who owns the shipments table"\ndescription: "Read before changing the shipments schema."\nx-okf-interview-anchors:\n  - src/parcels/migrate.py\n---\nBody.\n'
OLD = '---\ntype: Rule\ntitle: "Old retry rule"\nstatus: deprecated\nx-okf-interview-anchors: ["src/parcels"]\n---\nBody.\n'
EXISTING = "# Knowledge follow-ups\n\n* **F05** (open) - `src/parcels/carrier.py`. Why it matters: x. Ask: \"What retry count?\" Concept: carrier/retry.md\n"


def repo(tmp_path: Path) -> Path:
    for path, text in {"knowledge/index.md": ROOT_INDEX, "knowledge/carrier/retry.md": RETRY, "knowledge/carrier/owner.md": OWNER, "knowledge/carrier/old.md": OLD, "knowledge-followups.md": EXISTING}.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    return tmp_path


def record(rid: str, origin: str, text: str, files=("src/parcels/carrier.py", "tests/test_carrier.py")) -> dict:
    return {"record_id": rid, "changed_files": [{"path": f, "status": "M"} for f in files], "friction": [{"category": "other", "origin": origin, "text": text, "source": "event"}]}


NOTES = [
    record("a@1", "task-context", "Ticket gave no retry count or backoff; F05 is open, so I guessed 3 attempts"),
    record("b@2", "task-context", "No retry count or backoff given; guessed"),
    record("c@3", "verification", "pytest needs gen_rates.py first"),
    record("d@4", "conflicting-knowledge", "migrate.py comment says ops owns the shipments table but the rule says nobody knows", files=("src/parcels/migrate.py",)),
]


def test_entries_group_rank_and_skip_setup(tmp_path):
    root = repo(tmp_path)
    path, entries = okf_followups.write(root, "knowledge", NOTES)
    assert path == root / "knowledge-followups.md"
    assert len(entries) == 2  # two retry notes merge; the verification note is left to the report
    retry, owner = entries
    assert retry.startswith("* **F06** (open) - `src/parcels/carrier.py#CarrierClient.create_label`.")
    assert "2 agents had to guess" in retry and "Concept: carrier/retry.md." in retry and "Related: F05." in retry
    assert "old.md" not in retry  # deprecated concepts are skipped
    assert retry.count("\n  * Q: What should an agent changing `src/parcels/carrier.py#CarrierClient.create_label` have known") == 2  # one checkable question per distinct note
    assert owner.startswith("* **F07** (open) - `src/parcels/migrate.py`.") and "disagrees with another source" in owner and "Concept: carrier/owner.md." in owner
    text = path.read_text(encoding="utf-8")
    assert text.startswith(EXISTING) and text.count("fbl:") == 3


def test_rerun_adds_nothing_and_dry_run_writes_nothing(tmp_path):
    root = repo(tmp_path)
    okf_followups.write(root, "knowledge", NOTES)
    before = (root / "knowledge-followups.md").read_text(encoding="utf-8")
    assert okf_followups.write(root, "knowledge", NOTES)[1] == []
    _, entries = okf_followups.write(root, "knowledge", NOTES + [record("e@5", "task-context", "No dedupe window known for the carrier")], dry_run=True)
    assert len(entries) == 1 and entries[0].startswith("* **F08**")
    assert (root / "knowledge-followups.md").read_text(encoding="utf-8") == before


def test_new_file_gets_a_header(tmp_path):
    root = repo(tmp_path)
    (root / "knowledge-followups.md").unlink()
    path, entries = okf_followups.write(root, "knowledge", NOTES[:1])
    assert path.read_text(encoding="utf-8").startswith("# Knowledge follow-ups\n\nOpen questions for the `knowledge/` bundle.")
    assert entries[0].startswith("* **F01**") and "Related" not in entries[0]


def test_cli_finds_the_bundle(tmp_path, monkeypatch, capsys):
    import subprocess
    root = repo(tmp_path / "r")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@e.invalid", "-c", "user.name=t", "commit", "-qm", "x"], cwd=root, check=True)
    monkeypatch.setattr(review, "load_records", lambda *a, **k: (NOTES, 0, 0))
    assert review.main(["--insights", str(tmp_path / "ins"), "okf-followups", "--repo", str(root), "--dry-run"]) == 0
    assert "would add 2 follow-up(s)" in capsys.readouterr().out
    empty = tmp_path / "empty"
    empty.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=empty, check=True)
    assert review.main(["--insights", str(tmp_path / "ins"), "okf-followups", "--repo", str(empty)]) == 1


def test_note_already_logged_on_the_spot_is_not_added_again(tmp_path: Path):
    root = repo(tmp_path)
    notes = [record("c@1", "task-context", "Retry count undecided; logged it (follow-up F05)"),
             record("d@1", "task-context", "Retry count undecided, F05 still open, guessed 3")]
    _, entries = okf_followups.write(root, "knowledge", notes)
    assert len(entries) == 1 and "Related: F05." in entries[0] and "logged it" not in entries[0]
