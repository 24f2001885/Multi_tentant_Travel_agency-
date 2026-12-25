"""Merge non-empty GitHub secret overrides into the production environment file."""

from __future__ import annotations

import pathlib
import sys


def merge_env_files(target_path: pathlib.Path, updates_path: pathlib.Path) -> None:
    """Update matching keys or append new keys from updates_path into target_path."""
    if not updates_path.exists():
        return

    updates: dict[str, str] = {}
    for raw_line in updates_path.read_text(encoding="utf-8").splitlines():
        if "=" not in raw_line:
            continue
        key, value = raw_line.strip().split("=", 1)
        if key and value:
            updates[key] = value

    if target_path.exists() and updates:
        new_lines: list[str] = []
        seen: set[str] = set()
        for line in target_path.read_text(encoding="utf-8").splitlines(keepends=True):
            stripped = line.strip()
            if "=" in line and stripped and not stripped.startswith("#"):
                key = line.split("=", 1)[0].strip()
                if key in updates:
                    new_lines.append(f"{key}={updates[key]}\n")
                    seen.add(key)
                    continue
            new_lines.append(line)

        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        for key, value in updates.items():
            if key not in seen:
                new_lines.append(f"{key}={value}\n")
        target_path.write_text("".join(new_lines), encoding="utf-8")

    updates_path.unlink(missing_ok=True)


if __name__ == "__main__":
    prod_env = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".env.production")
    updates_env = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else ".env.updates")
    merge_env_files(prod_env, updates_env)
