"""Inspect repository guidance from a committed Git tree."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


GUIDANCE_PREFIXES = (
    ".agents/skills/",
    ".claude/skills/",
    "okf/",
    "docs/adr/",
    "docs/ard/",
)
GUIDANCE_FILES = {"AGENTS.md", "CLAUDE.md", "service.yaml", "service.yml"}
_OKF_VERSION = re.compile(rb"^okf_version\s*:", re.M)


def declares_okf(head: bytes) -> bool:
    """True when an index.md starts with frontmatter that declares okf_version.

    OKF v0.3 (sections 2 and 8.1): a bundle-root index.md with frontmatter marks
    the bundle root when the bundle is a subdirectory of a larger repository.
    The specification does not fix the directory name.
    """
    text = head[3:] if head.startswith(b"\xef\xbb\xbf") else head
    if not text.startswith(b"---"):
        return False
    end = re.search(rb"^---[ \t]*$", text[3:], re.M)
    if end is None:
        return False
    return bool(_OKF_VERSION.search(text[3:3 + end.start()]))


def okf_roots(index_heads: dict[str, bytes]) -> tuple[str, ...]:
    """Bundle roots ("" for the repository root) from index.md paths and their first bytes."""
    roots = set()
    for path, head in index_heads.items():
        if (path == "index.md" or path.endswith("/index.md")) and declares_okf(head):
            roots.add(path[: -len("index.md")].rstrip("/"))
    return tuple(sorted(roots))


def is_okf_path(path: str, roots: tuple[str, ...] = ()) -> bool:
    """True for a file inside an OKF bundle: okf/ (the original convention) or a detected root."""
    if path == "okf" or path.startswith("okf/"):
        return True
    for root in roots:
        if root == "":
            if path.endswith(".md"):
                return True
        elif path.startswith(root + "/"):
            return True
    return False


def is_guidance_path(path: str, roots: tuple[str, ...] = ()) -> bool:
    return path in GUIDANCE_FILES or path.startswith(GUIDANCE_PREFIXES) or is_okf_path(path, roots)


@dataclass(frozen=True)
class Tree:
    files: tuple[str, ...]
    blob_shas: dict[str, str]
    blobs: dict[str, bytes]
    okf_roots: tuple[str, ...] = ()


def _is_skill(path: str) -> bool:
    return path.startswith(".agents/skills/") or path.startswith(".claude/skills/")


def inspect(tree: Tree, changed_paths: set[str]) -> dict:
    paths = set(tree.files)
    agents = "AGENTS.md" in paths
    claude = "CLAUDE.md" in paths
    service = "service.yaml" in paths or "service.yml" in paths
    okf = any(is_okf_path(p, tree.okf_roots) for p in paths)
    adr = any(p.startswith("docs/adr/") or p.startswith("docs/ard/") for p in paths)
    api_schema = any(
        (p.startswith(("api/", "schemas/", "openapi/")) and p.lower().endswith((".json", ".yaml", ".yml")))
        or p.lower().endswith(("openapi.json", "openapi.yaml", "openapi.yml", "swagger.json", "swagger.yaml"))
        for p in paths
    )
    skills = sorted({p.split("/")[2] for p in paths if _is_skill(p) and len(p.split("/")) > 3})
    relevant = {
        p for p in changed_paths
        if p.endswith((".md", ".yaml", ".yml", ".json"))
        or is_guidance_path(p, tree.okf_roots)
    }
    digest_items = []
    digest_paths = [p for p in paths if is_guidance_path(p, tree.okf_roots)]
    for path in sorted(digest_paths):
        digest_items.append(path.encode() + b"\0" + tree.blob_shas[path].encode())

    references: set[str] = set()
    if agents:
        text = tree.blobs["AGENTS.md"].decode("utf-8", errors="replace")
        for match in re.findall(r"\[[^\]]*\]\(([^)]+)\)|`([^`]+)`", text):
            candidate = next((value for value in match if value), "").split("#", 1)[0].strip()
            if candidate.startswith("./"):
                candidate = candidate[2:]
            if candidate and not candidate.startswith(("http://", "https://", "/")) and candidate in paths:
                references.add(candidate)

    return {
        "digest": hashlib.sha256(b"\n".join(digest_items)).hexdigest(),
        "file_count": len(digest_paths),
        "skills_available": skills,
        "agents_md_referenced_paths": sorted(references),
        "guidance_changed": bool(set(digest_paths) & changed_paths),
    }, {
        "agents_md_present": agents,
        "claude_md_present": claude,
        "service_yaml_present": service,
        "okf_present": okf,
        "adr_present": adr,
        "api_schema_present": api_schema,
        "skills_present": bool(skills),
        "readme_present": "README.md" in paths,
        "relevant_docs_changed": bool(relevant),
    }
