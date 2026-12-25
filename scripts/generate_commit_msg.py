r"""
Conventional Commit message generator for TMA Platform.

Inspects staged Git changes (`git diff --cached`) and generates a ready-to-use
Conventional Commit message deterministically offline, with optional Gemini API
or local Ollama support when configured (`TMA_AI_COMMIT=1` or `--ai`).

Can be invoked:
  1. Directly: `python scripts/generate_commit_msg.py`
  2. Via dev tools: `.\dev.ps1 commit-draft` or `make commit-draft`
  3. As a Git `prepare-commit-msg` hook: `python scripts/generate_commit_msg.py --hook <msg_file> [source]`
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request


SCOPE_RULES: list[tuple[str, str]] = [
    (r"^app/tenancy/", "tenancy"),
    (r"^app/platform/", "platform"),
    (r"^app/auth/", "auth"),
    (r"^app/admin/", "admin"),
    (r"^app/staff/", "staff"),
    (r"^app/trekker/", "trekker"),
    (r"^app/public/", "public"),
    (r"^app/tickets/", "tickets"),
    (r"^app/api/", "api"),
    (r"^app/services/branding", "branding"),
    (r"^app/services/booking|^app/services/payment|^app/services/refund|^app/services/waitlist|^app/services/coupon|^app/services/invoice", "booking"),
    (r"^app/services/", "services"),
    (r"^app/models/", "models"),
    (r"^app/templates/admin/", "ui-admin"),
    (r"^app/templates/shared/", "ui-shared"),
    (r"^app/templates/", "templates"),
    (r"^app/static/", "static"),
    (r"^migrations/", "db"),
    (r"^tests/isolation/", "isolation"),
    (r"^tests/security_swarm/", "security"),
    (r"^tests/e2e/", "e2e"),
    (r"^tests/", "tests"),
    (r"^\.github/workflows/", "ci"),
    (r"^\.env", "config"),
    (r"^(dev\.ps1|Makefile|\.pre-commit-config\.yaml|pyproject\.toml|\.flake8|pytest\.ini|requirements.*\.txt)$", "devtools"),
    (r"^docs/|README\.md$", "docs"),
]


def _run_git(args: list[str]) -> str:
    res = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode != 0:
        return ""
    return res.stdout


def _detect_scopes(paths: list[str]) -> list[str]:
    scopes: list[str] = []
    for path in paths:
        norm = path.replace("\\", "/")
        matched = None
        for pattern, scope in SCOPE_RULES:
            if re.search(pattern, norm):
                matched = scope
                break
        if matched is None:
            matched = Path(norm).stem
        if matched not in scopes:
            scopes.append(matched)
    return scopes


def _infer_type(entries: list[tuple[str, str]], diff_text: str) -> str:
    paths = [p.replace("\\", "/") for _, p in entries]
    statuses = [s for s, _ in entries]
    diff_lower = diff_text.lower()

    if paths and all(p.startswith("tests/") or p == "pytest.ini" for p in paths):
        return "test"
    if paths and all(p.startswith("docs/") or p.endswith(".md") for p in paths):
        return "docs"
    if paths and all(p.startswith(".github/workflows/") for p in paths):
        return "ci"
    if paths and all(
        re.search(r"^(dev\.ps1|Makefile|\.pre-commit-config\.yaml|pyproject\.toml|\.flake8|requirements.*\.txt|docs/)", p)
        for p in paths
    ):
        return "chore"

    fix_signals = (
        "fix",
        "defusedxml",
        "lazyload",
        "with_for_update",
        "db.session.get",
        "db.get_or_404",
        "selectchoice",
        "ratelimit_storage_uri",
        "filterwarnings",
        "text-white",
    )
    if any(sig in diff_lower for sig in fix_signals):
        return "fix"

    if any(s == "A" for s in statuses) and any(p.startswith(("app/", "migrations/")) for p in paths):
        return "feat"

    if any(p.startswith("app/") for p in paths):
        return "fix" if "bug" in diff_lower or "error" in diff_lower else "feat"

    return "chore"


def _extract_highlights(entries: list[tuple[str, str]], diff_text: str) -> list[str]:
    highlights: list[str] = []
    diff_lower = diff_text.lower()
    paths = [p.replace("\\", "/") for _, p in entries]

    if "defusedxml" in diff_lower:
        highlights.append("parse SVG uploads with defusedxml to resolve Bandit B314")
    if "lazyload(trekdeparture.trek)" in diff_lower or 'lazy="select"' in diff_text:
        highlights.append("avoid outer join on TrekDeparture FOR UPDATE locks in PostgreSQL")
    if "db.session.get(" in diff_text or "db.get_or_404(" in diff_text:
        highlights.append("migrate legacy Query.get calls to SQLAlchemy 2.x Session.get")
    if "selectchoice(" in diff_lower:
        highlights.append("update WTForms field choices to SelectChoice")
    if "ratelimit_storage_uri" in diff_lower:
        highlights.append("configure explicit RATELIMIT_STORAGE_URI")
    if any(p.startswith("app/templates/admin/") for p in paths) and "sidebar_admin" in diff_text:
        highlights.append("remove duplicate admin sidebar wrappers and fix header contrast")
    if any(p in ("dev.ps1", "Makefile", "docs/DEV_TOOLS_GUIDE.md") for p in paths):
        highlights.append("add dev.ps1, Makefile, and developer command guide")

    if not highlights:
        # Fallback: inspect newly added functions/classes or summarize top changed files
        added_defs = re.findall(r"^\+\s*(?:def|class)\s+([A-Za-z0-9_]+)", diff_text, re.MULTILINE)
        if added_defs:
            uniq = list(dict.fromkeys(added_defs))[:3]
            highlights.append(f"update {', '.join(uniq)}")
        else:
            stems = [Path(p).name for p in paths[:3]]
            suffix = f" (+{len(paths) - 3} more)" if len(paths) > 3 else ""
            highlights.append(f"update {', '.join(stems)}{suffix}")

    return highlights


def build_deterministic_message(entries: list[tuple[str, str]], diff_text: str) -> str:
    paths = [p.replace("\\", "/") for _, p in entries]
    commit_type = _infer_type(entries, diff_text)
    scopes = _detect_scopes(paths)
    scope_str = ",".join(scopes[:2]) if scopes else "repo"

    highlights = _extract_highlights(entries, diff_text)
    subject = highlights[0]
    if len(highlights) > 1:
        subject = f"{highlights[0]} and {len(highlights) - 1} related update(s)"

    header = f"{commit_type}({scope_str}): {subject}"
    if len(header) > 72:
        max_sub = max(20, 72 - len(f"{commit_type}({scope_str}): ") - 3)
        header = f"{commit_type}({scope_str}): {subject[:max_sub].rstrip()}..."

    body_lines = []
    for h in highlights:
        body_lines.append(f"- {h[0].upper()}{h[1:]}")

    status_map = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed"}
    file_preview = paths[:8]
    if file_preview:
        body_lines.append("")
        body_lines.append("Changed files:")
        for (st, p) in entries[:8]:
            label = status_map.get(st[:1], "updated")
            body_lines.append(f"- [{label}] {p.replace(chr(92), '/')}")
        if len(entries) > 8:
            body_lines.append(f"- ... and {len(entries) - 8} more file(s)")

    return header + "\n\n" + "\n".join(body_lines) + "\n"


def _try_ollama(diff_text: str, paths: list[str]) -> str | None:
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    model = os.environ.get("OLLAMA_MODEL", "llama3.2")
    prompt = (
        "Write a concise Conventional Commit message (header <= 72 chars + 2-4 bullet points) "
        "for these staged git changes. Output ONLY the commit message, no markdown fences.\n\n"
        f"Files:\n{chr(10).join(paths[:30])}\n\nDiff:\n{diff_text[:4000]}"
    )
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        f"{host}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:  # nosec B310
            data = json.loads(resp.read().decode("utf-8"))
            text = (data.get("response") or "").strip()
            return text + "\n" if text else None
    except (OSError, urllib.error.URLError, ValueError):
        return None


def _try_gemini(diff_text: str, paths: list[str]) -> str | None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("GEMINI_COMMIT_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    prompt = (
        "Write a concise Conventional Commit message (header <= 72 chars + 2-4 bullet points) "
        "for these staged git changes. Output ONLY the commit message, no markdown fences.\n\n"
        f"Files:\n{chr(10).join(paths[:30])}\n\nDiff:\n{diff_text[:5000]}"
    )
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310
            data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates") or []
            if candidates:
                parts = (candidates[0].get("content") or {}).get("parts") or []
                if parts and parts[0].get("text"):
                    return parts[0]["text"].strip() + "\n"
    except (OSError, urllib.error.URLError, ValueError, KeyError, IndexError):
        return None
    return None


def _get_changes(include_unstaged_fallback: bool = True) -> tuple[list[tuple[str, str]], str, bool]:
    raw_status = _run_git(["diff", "--cached", "--name-status"])
    staged = True
    if not raw_status.strip() and include_unstaged_fallback:
        raw_status = _run_git(["diff", "--name-status"])
        untracked = _run_git(["ls-files", "--others", "--exclude-standard"])
        for u in untracked.splitlines():
            if u.strip():
                raw_status += f"\nA\t{u.strip()}"
        diff_text = _run_git(["diff"])
        staged = False
    else:
        diff_text = _run_git(["diff", "--cached"])

    entries: list[tuple[str, str]] = []
    for line in raw_status.splitlines():
        parts = line.strip().split("\t")
        if len(parts) >= 2:
            entries.append((parts[0], parts[-1]))
    return entries, diff_text, staged


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Conventional Commit messages from git diff.")
    parser.add_argument("--hook", help="Path to COMMIT_EDITMSG when invoked as prepare-commit-msg hook")
    parser.add_argument("--source", default="", help="Commit source passed by Git ($2)")
    parser.add_argument("--ai", action="store_true", help="Try Gemini or Ollama before deterministic fallback")
    parser.add_argument("--staged-only", action="store_true", help="Require staged changes only")
    args = parser.parse_args()

    # In hook mode, do not overwrite explicit -m, merge, squash, or amend messages
    if args.hook and args.source in ("message", "template", "merge", "squash", "commit"):
        return 0

    entries, diff_text, is_staged = _get_changes(include_unstaged_fallback=not args.staged_only and not args.hook)
    if not entries:
        if args.hook:
            return 0
        print("No changed files detected.", file=sys.stderr)
        return 1

    use_ai = args.ai or os.environ.get("TMA_AI_COMMIT", "").lower() in ("1", "true", "yes")
    msg: str | None = None
    if use_ai:
        paths = [p for _, p in entries]
        msg = _try_gemini(diff_text, paths) or _try_ollama(diff_text, paths)

    if not msg:
        msg = build_deterministic_message(entries, diff_text)

    if args.hook:
        msg_path = Path(args.hook)
        existing = msg_path.read_text(encoding="utf-8", errors="replace") if msg_path.exists() else ""
        # Prepend generated message before Git's '#' comment lines
        msg_path.write_text(msg + "\n" + existing, encoding="utf-8")
        return 0

    if not is_staged:
        print("# Preview from unstaged/untracked changes (stage with `git add` before committing):", file=sys.stderr)
    print(msg, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
