#!/usr/bin/env python3
"""Validate portable blueprint hygiene and zero-credential cleanliness.

Scans every text file under the blueprint root (or --root) and reports one
line per hit. Exit 0 and print `OK` when clean, exit 1 otherwise.

Checks:
  * phone numbers (North American formats);
  * email addresses whose domain is not one of the reserved example domains;
  * absolute home-directory paths (`/Users/<name>`, `/home/<name>`);
  * Matrix room ids (`!opaque:server`);
  * API key and token shapes (OpenAI/Anthropic `sk-`, GitHub `ghp_`/`gho_`/`github_pat_`,
    Slack `xox?-` and `xapp-`, AWS `AKIA`, Google `AIza`, Stripe live keys, JWTs,
    private key blocks);
  * private mDNS and LAN host names (`*.local`, `*.lan`, `*.internal`, `*.home.arpa`);
  * private and tailnet IPv4 addresses (10/8, 172.16/12, 192.168/16, 100.64/10);
  * personal Matrix user ids (`@name:server`);
  * the Unicode em dash, U+2014, in any text file;
  * deny-list terms supplied by the publisher, never stored in this file:
    --deny "Acme Corp,Jane" (comma separated), the SANITIZE_DENY env var (comma
    separated), and SANITIZE_DENY_FILE (path to a newline-separated file; `#` comments).

With --git, the repository history containing --root is checked too: every commit
author and committer email must use an allowed domain, and every author and
committer timezone must be +0000.

    python3 scripts/verify_sanitized.py
    python3 scripts/verify_sanitized.py --root /path/to/tree --deny "Acme Corp,Jane"
    SANITIZE_DENY_FILE=~/.sanitize-deny python3 scripts/verify_sanitized.py --git
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

BLUEPRINT_ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".ico", ".woff", ".woff2"}
ALLOWED_EMAIL_DOMAINS = frozenset({"example.com", "example.org", "example.net",
                                   "users.noreply.github.com", "noreply.anthropic.com"})
# git@github.com is the public SSH remote user, documented in PUBLISHING.md.
ALLOWED_EMAILS = frozenset({"noreply" + "@" + "anthropic.com", "git" + "@" + "github.com"})
# Public cloud metadata names occur in defensive SSRF blocklists.
# The private-host pattern matches the final two labels.
ALLOWED_HOSTS = frozenset({"localhost", "google.internal", "metadata.google.internal"})

EM_DASH = "\u2014"
_AT = "@"
_HOME_MAC = "/" + "Users" + "/"
_HOME_LINUX = "/" + "home" + "/"

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("phone number", re.compile(r"(?<![\w.])(?:\+?1[-. ]?)?\(?[2-9]\d{2}\)?[-. ][2-9]\d{2}[-. ]\d{4}(?![\w.])")),
    ("email address", re.compile(r"\b[A-Za-z0-9._%+-]+" + _AT + r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("home directory path", re.compile(re.escape(_HOME_MAC) + r"(?!Shared\b|you\b|<|\{\{|\$)[A-Za-z][\w.-]*")),
    ("home directory path", re.compile(re.escape(_HOME_LINUX) + r"(?!you\b|<|\{\{|\$)[a-z][\w.-]*")),
    ("matrix room id", re.compile(r"!" + r"[A-Za-z0-9]{12,}:[A-Za-z0-9.-]+")),
    ("api key (sk-)", re.compile(r"\bsk-" + r"(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("github token", re.compile(r"\b(?:gh" + r"[pousr]_[A-Za-z0-9]{20,}|github" + r"_pat_[A-Za-z0-9_]{20,})")),
    ("slack token", re.compile(r"\bxox" + r"[abprs]-[A-Za-z0-9-]{10,}")),
    ("slack app token", re.compile(r"\bxa" + r"pp-\d-[A-Za-z0-9-]+")),
    ("aws access key", re.compile(r"\bAK" + r"IA[0-9A-Z]{16}\b")),
    ("google api key", re.compile(r"\bAI" + r"za[0-9A-Za-z_-]{35}")),
    ("stripe live key", re.compile(r"\bsk_" + r"live_[0-9A-Za-z]{24,}")),
    ("jwt", re.compile(r"\bey" + r"J[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("private host name", re.compile(r"\b[\w-]+\." + r"(?:local|lan|internal|home\.arpa)\b")),
    ("private ip address", re.compile(r"(?<![\w.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168|"
                                      r"100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![\w.])")),
    ("matrix user id", re.compile(r"(?<![\w])@[a-z0-9._=-]{2,}:[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIV" + r"ATE KEY-----")),
]


def email_allowed(value: str) -> bool:
    value = value.lower()
    return value in ALLOWED_EMAILS or value.rsplit(_AT, 1)[-1] in ALLOWED_EMAIL_DOMAINS


def deny_terms(extra: str | None) -> list[str]:
    terms: list[str] = []
    for source in (extra, os.environ.get("SANITIZE_DENY")):
        if source:
            terms.extend(t.strip() for t in source.split(",") if t.strip())
    deny_file = os.environ.get("SANITIZE_DENY_FILE")
    if deny_file:
        path = Path(deny_file).expanduser()
        if not path.is_file():
            raise SystemExit(f"FAIL SANITIZE_DENY_FILE requires a readable file: {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                terms.append(line)
    return terms


def iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            if path.suffix.lower() in BINARY_SUFFIXES:
                continue
            yield path


def scan_text(rel: str, text: str, terms: list[str]) -> list[str]:
    hits: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if EM_DASH in line:
            hits.append(f"{rel}:{lineno}: em dash (U+2014)")
        for label, pattern in PATTERNS:
            for match in pattern.finditer(line):
                value = match.group(0)
                if label == "email address" and email_allowed(value):
                    continue
                if label == "private host name" and value.lower() in ALLOWED_HOSTS:
                    continue
                hits.append(f"{rel}:{lineno}: {label}: {value[:40]}")
        lowered = line.lower()
        for term in terms:
            if term.lower() in lowered:
                hits.append(f"{rel}:{lineno}: deny-listed term")
    return hits


def scan(root: Path, terms: list[str]) -> tuple[int, list[str]]:
    count = 0
    hits: list[str] = []
    for path in iter_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            hits.append(f"{path.relative_to(root)}: provide UTF-8 text for portable kit verification")
            continue
        count += 1
        hits.extend(scan_text(str(path.relative_to(root)), text, terms))
        if any(t.lower() in str(path.relative_to(root)).lower() for t in terms):
            hits.append(f"{path.relative_to(root)}: deny-listed term in file name")
    return count, hits


def scan_git(root: Path, terms: list[str]) -> tuple[int, list[str]]:
    """Check commit identity metadata across every ref of the repository containing root."""
    result = subprocess.run(["git", "-C", str(root), "log", "--all", "--format=%H|%ae|%ce|%ad|%cd", "--date=raw"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return 0, [f"git history: provide a git repository at {root}: {result.stderr.strip()}"]
    hits: list[str] = []
    rows = [line for line in result.stdout.splitlines() if line.strip()]
    for row in rows:
        sha, author, committer, authored, committed = (row.split("|") + ["", "", "", ""])[:5]
        for role, email in (("author", author), ("committer", committer)):
            if not email_allowed(email):
                hits.append(f"git {sha[:12]}: {role} email outside allowed domains: {email[:40]}")
            if any(t.lower() in email.lower() for t in terms):
                hits.append(f"git {sha[:12]}: {role} email contains a deny-listed term")
        for role, stamp in (("author", authored), ("committer", committed)):
            offset = stamp.split()[-1] if stamp.split() else ""
            if offset != "+0000":
                hits.append(f"git {sha[:12]}: {role} timezone {offset or '?'} requires +0000")
    return len(rows), hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(BLUEPRINT_ROOT))
    parser.add_argument("--deny", help="extra comma-separated deny-list terms")
    parser.add_argument("--git", action="store_true", help="also check commit emails and timezones in git history")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    terms = deny_terms(args.deny)
    count, hits = scan(root, terms)
    commits = 0
    if args.git:
        commits, git_hits = scan_git(root, terms)
        hits.extend(git_hits)
    for hit in hits:
        print(f"FAIL {hit}")
    history = f", {commits} commit(s) checked" if args.git else ""
    if hits:
        print(f"FAIL {len(hits)} finding(s) across {count} file(s) under {root.name}/{history}")
        return 1
    print(f"OK sanitized: {count} files scanned under {root.name}/{history}, 0 findings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
