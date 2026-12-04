"""OKF bundles are found by their root index.md, not by a fixed directory name."""

from __future__ import annotations

import subprocess
from pathlib import Path

from feedback_loop.guidance import declares_okf, is_guidance_path, okf_roots
from feedback_loop.record import build_record, okf_roots_at

from test_stage1 import commit, git_env


ROOT_INDEX = '---\nokf_version: "0.3"\ntitle: Team knowledge\n---\n\n* [carrier/](carrier/index.md) - carrier rules\n'


def repo_with(tmp_path: Path, files: dict[str, str]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=git_env(), check=True)
    for path, text in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    commit(repo, "initial")
    return repo


def test_declares_okf_needs_frontmatter_with_version():
    assert declares_okf(ROOT_INDEX.encode())
    assert declares_okf(b"\xef\xbb\xbf" + ROOT_INDEX.encode())
    assert not declares_okf(b"# Carrier\n\n* [rule](rule.md) - x\n")
    assert not declares_okf(b"---\ntitle: docs site\n---\nokf_version: 0.3 in the body\n")
    assert not declares_okf(b"---\nokf_version: 0.3\n")


def test_roots_and_paths():
    roots = okf_roots({"knowledge/index.md": ROOT_INDEX.encode(), "knowledge/carrier/index.md": b"# Hard rules\n", "docs/index.md": b"# Docs\n"})
    assert roots == ("knowledge",)
    assert is_guidance_path("knowledge/carrier/retry.md", roots)
    assert not is_guidance_path("knowledgebase/x.md", roots)
    assert is_guidance_path("okf/legacy.md")
    assert not is_guidance_path("docs/guide.md", roots)


def test_bundle_under_knowledge_counts_as_guidance(tmp_path):
    repo = repo_with(tmp_path, {"AGENTS.md": "# Agents\n", "src/app.py": "x = 1\n", "knowledge/index.md": ROOT_INDEX, "knowledge/carrier/index.md": "# Hard rules\n", "knowledge/carrier/retry.md": "---\ntype: Rule\n---\nRetry only timeouts.\n"})
    assert okf_roots_at(repo) == ("knowledge",)
    first = build_record(repo)
    assert first["documentation"]["okf_present"] is True
    assert first["guidance"]["file_count"] == 4

    (repo / "knowledge/carrier/retry.md").write_text("---\ntype: Rule\n---\nRetry only timeouts and 5xx.\n", encoding="utf-8")
    commit(repo, "update a concept")
    second = build_record(repo)
    assert second["guidance"]["guidance_changed"] is True
    assert second["guidance"]["digest"] != first["guidance"]["digest"]
    assert second["diff_stats"]["by_category"]["guidance"] == 1


def test_plain_docs_index_is_not_a_bundle(tmp_path):
    repo = repo_with(tmp_path, {"AGENTS.md": "# Agents\n", "docs/index.md": "# Docs\n", "src/app.py": "x = 1\n"})
    record = build_record(repo)
    assert record["documentation"]["okf_present"] is False
    assert record["guidance"]["file_count"] == 1
