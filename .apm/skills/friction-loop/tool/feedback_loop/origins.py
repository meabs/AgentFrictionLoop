"""Where a friction note originated, which decides who can fix it. Optional next to the older category."""

from __future__ import annotations

ORIGINS = (
    "repository-discovery",   # agent could not find a contract, doc or entry point that exists
    "task-context",          # the task itself lacked an acceptance criterion, constraint or input
    "execution-environment", # a prerequisite, migration, tool or service was missing or out of order
    "verification",          # agent could not establish whether its change was correct
    "conflicting-knowledge", # two sources disagreed, or a doc contradicted the implementation
    "code-defect",           # the code itself is wrong: a bug found while working, not a gap in the docs
)

# Used when a note gives only --origin, so older consumers that read `category` still get a valid value.
DEFAULT_CATEGORY = {
    "repository-discovery": "missing-doc",
    "task-context": "other",
    "execution-environment": "setup",
    "verification": "test-order",
    "conflicting-knowledge": "unclear-instruction",
    "code-defect": "other",
}

# Who fixes it, decided when the note is filed so nobody has to triage it later.
KIND = {
    "execution-environment": "setup",
    "verification": "setup",
    "repository-discovery": "setup",
    "task-context": "knowledge",
    "conflicting-knowledge": "knowledge",
    "code-defect": "code",
}

NEXT_STEP = {
    "setup": ("propose the fix now: the smallest change to a script or AGENTS.md that would have saved you this. "
              "Make it its own small PR on a separate branch if you can open PRs here (keep it out of the task's change); "
              "otherwise put the proposed diff in your summary."),
    "knowledge": ("only a person can answer this. {okf}"
                  "Say in your summary what you assumed instead."),
    "code": "describe the bug in your summary (where, what goes wrong, how you found it) so a person can file it; "
            "fix it only if it is inside the task.",
}


def next_step(origin: str | None, bundle_followups: str | None = None, has_script: bool = False) -> str:
    kind = KIND.get(origin or "")
    if not kind:
        return ""
    okf = ""
    if kind == "knowledge" and bundle_followups:
        cmd = (f'python3 scripts/followups.py add {bundle_followups} --anchor <path#symbol> --q "<the question>"' if has_script
               else f"add an entry with a `Q:` line to {bundle_followups}")
        okf = f"This repository has an OKF bundle: log the question now ({cmd}) and end this note with (follow-up Fnn). "
    return f"sorted as {kind}: " + NEXT_STEP[kind].format(okf=okf)


def valid(value: object) -> str | None:
    return value if isinstance(value, str) and value in ORIGINS else None
