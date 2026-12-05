#!/usr/bin/env python3
"""Secret scanner for MultiPlatformPublisher.

Scans the work tree, the staged index, or the whole Git history for credential
shapes. It prints ``path:line: rule`` only -- never the matched value, so a hit
is safe to paste into a report or an issue.

Usage::

    python scripts/security/scan_secrets.py --worktree    # tracked + untracked
    python scripts/security/scan_secrets.py --staged      # what `git commit` would take
    python scripts/security/scan_secrets.py --history     # every blob ever committed

Exit code ``0`` means clean, ``1`` means at least one hit (stop the release),
``2`` means the scanner itself could not run.

No third-party dependency: it only needs Python 3.11+ and ``git`` on PATH.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

# --- rules -----------------------------------------------------------------
# Each rule is a name and a compiled pattern. Names are stable: the same name
# appears in .gitleaks.toml and in the tests that assert this scanner works.
RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("telegram-bot-token", re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")),
    ("telegram-session-string", re.compile(r"\b1[BV][A-Za-z0-9_\-+/=]{40,}")),
    ("api-hash-hex32", re.compile(r"\bapi_?hash\b\s*[:=]\s*[\"'][0-9a-fA-F]{32}\b", re.I)),
    ("hex32-assignment", re.compile(r"=\s*[\"'][0-9a-fA-F]{32}[\"']")),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{25,}")),
    ("db-url-with-password", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^\s:@/]+:[^\s@/]{4,}@", re.I)),
    ("long-base64-blob", re.compile(r"[\"']([A-Za-z0-9+/]{80,}={0,2})[\"']")),
)

# Values that are obviously fake. Telegram's own documentation uses
# 123456:AAF...; the tests reuse it so a real token can never hide behind it.
FAKE_VALUES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b123456:AAF[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bsk-(?:test|fake|dummy)[A-Za-z0-9_-]*"),
)

# Test fixtures that intentionally embed a fake credential shape. Scoped to the
# exact file and rule so a real secret in a neighbouring test still fails.
ALLOWED: dict[str, set[str]] = {
    "tests/test_ai_healer.py": {"telegram-bot-token", "openai-key"},
    "tests/test_app_e2e.py": {"telegram-bot-token"},
    "tests/test_redaction.py": {"telegram-bot-token"},
    "scripts/security/scan_secrets.py": {"telegram-bot-token", "openai-key"},
}

SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    ".ruff_cache", "build", "dist", "tools", "_pre_fix_snapshot_20261128_142222",
    "archive", ".freebuff", ".cloud-attachments",
}

BINARY_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".zip", ".exe", ".dll",
    ".pyd", ".so", ".woff", ".woff2", ".ttf", ".db", ".sqlite", ".sqlite3",
    ".pdf", ".pyc", ".enc",
}

MAX_BYTES = 3_000_000


def _git(*args: str) -> bytes:
    return subprocess.run(("git",) + args, capture_output=True, check=False).stdout


def _skipped(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    if any(p in SKIP_DIRS for p in parts):
        return True
    if any(p.startswith("_pre_fix_snapshot_") for p in parts):
        return True
    return os.path.splitext(path)[1].lower() in BINARY_EXT


def _flagged(path: str, text: str) -> list[str]:
    """Return ``path:line: rule`` hits. The matched text never leaves this function."""
    hits: list[str] = []
    allowed = ALLOWED.get(path.replace("\\", "/"), set())
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        sample = line[:400]
        fake = any(rx.search(sample) for rx in FAKE_VALUES)
        for name, rx in RULES:
            if name in allowed:
                continue
            match = rx.search(sample)
            if not match:
                continue
            if fake and name in {"telegram-bot-token", "openai-key"}:
                continue
            hits.append(f"{path}:{number}: {name}")
    return hits


def scan_worktree() -> list[str]:
    listing = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    names = [n for n in listing.split(b"\0") if n]
    hits: list[str] = []
    for raw in names:
        path = raw.decode("utf-8", "replace")
        if _skipped(path):
            continue
        try:
            if os.path.getsize(path) > MAX_BYTES:
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                hits.extend(_flagged(path, handle.read()))
        except OSError:
            continue
    return hits


def scan_staged() -> list[str]:
    listing = _git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACM")
    hits: list[str] = []
    for raw in [n for n in listing.split(b"\0") if n]:
        path = raw.decode("utf-8", "replace")
        if _skipped(path):
            continue
        blob = _git("show", f":{path}")
        hits.extend(_flagged(path, blob.decode("utf-8", "replace")))
    return hits


def scan_history() -> list[str]:
    hits: list[str] = []
    seen: set[str] = set()
    commits = _git("rev-list", "--all").decode().split()
    for commit in commits:
        tree = _git("ls-tree", "-r", commit).decode("utf-8", "replace")
        for row in tree.splitlines():
            meta, _, path = row.partition("\t")
            fields = meta.split()
            if len(fields) < 3 or fields[1] != "blob":
                continue
            if _skipped(path):
                continue
            blob = fields[2]
            if blob in seen:
                continue
            seen.add(blob)
            data = _git("cat-file", "-p", blob)
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for hit in _flagged(path, text):
                hits.append(f"{commit[:8]}:{hit}")
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--worktree", action="store_true", help="tracked + untracked files (default)")
    mode.add_argument("--staged", action="store_true", help="only what is staged for commit")
    mode.add_argument("--history", action="store_true", help="every blob in Git history")
    args = parser.parse_args(argv)

    if subprocess.run(("git", "rev-parse", "--git-dir"), capture_output=True).returncode != 0:
        print("scan_secrets: not a Git repository", file=sys.stderr)
        return 2

    if args.staged:
        hits, label = scan_staged(), "staged"
    elif args.history:
        hits, label = scan_history(), "git history"
    else:
        hits, label = scan_worktree(), "work tree"

    # Sorted and unique: a rule may match the same line twice, and history
    # revisits the same path once per commit.
    for hit in sorted(set(hits)):
        print(hit)

    if hits:
        print(
            f"\nscan_secrets: {len(set(hits))} hit(s) in the {label}. "
            "STOP: do not commit or push. Rotate anything real.",
            file=sys.stderr,
        )
        return 1

    print(f"scan_secrets: clean ({label}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
