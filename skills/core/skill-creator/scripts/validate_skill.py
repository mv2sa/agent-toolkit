#!/usr/bin/env python3
"""Deterministic OpenCode V2 skill structural validator."""

from __future__ import annotations

import re
import sys
from pathlib import Path

KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gh[pou]_[A-Za-z0-9]{20,}|op:[0-9a-f]{32,}|/home/[a-zA-Z0-9._-]+/)"
)
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        raise ValueError("Missing opening YAML frontmatter '---'")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError("Missing closing YAML frontmatter '---'")
    fm_block = text[4:end]
    body = text[end + 5 :]
    fields: dict[str, str] = {}
    for line in fm_block.splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip().strip('"').strip("'")
    return fields, body


def validate_skill_dir(skill_dir: Path, *, max_lines: int = 500) -> list[str]:
    errors: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return [f"Missing SKILL.md in {skill_dir}"]

    text = skill_md.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) > max_lines:
        errors.append(f"{skill_md}: {len(lines)} lines exceeds budget ({max_lines})")

    try:
        fm, body = parse_frontmatter(text)
    except ValueError as exc:
        return [f"{skill_md}: {exc}"]

    name = fm.get("name", "")
    desc = fm.get("description", "")
    if not name or not KEBAB_RE.match(name):
        errors.append(f"{skill_md}: invalid or missing kebab-case name {name!r}")
    if name and name != skill_dir.name:
        errors.append(f"{skill_md}: frontmatter name {name!r} != directory name {skill_dir.name!r}")
    if len(desc) < 30:
        errors.append(f"{skill_md}: description too short (<30 chars) to trigger reliably")
    if len(desc) > 1024:
        errors.append(f"{skill_md}: description too long (>1024 chars)")

    # Verify relative markdown links resolve inside skill_dir
    for target in LINK_RE.findall(body):
        clean = target.split("#", 1)[0].strip()
        if not clean or clean.startswith(("http://", "https://", "mailto:")):
            continue
        if not (skill_dir / clean).exists():
            errors.append(f"{skill_md}: broken relative link {target!r}")

    # Check for accidentally embedded secrets or personal home paths
    for f in sorted(skill_dir.rglob("*")):
        if f.is_file() and f.suffix in {".md", ".py", ".sh", ".json", ".yaml", ".yml", ".txt"}:
            content = f.read_text(encoding="utf-8", errors="replace")
            if m := SECRET_RE.search(content):
                errors.append(f"{f}: matched forbidden secret/personal-path pattern {m.group(0)[:24]!r}")

    return errors


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: validate_skill.py <skill-dir> [...]", file=sys.stderr)
        return 2
    all_errors: list[str] = []
    for arg in sys.argv[1:]:
        all_errors.extend(validate_skill_dir(Path(arg)))
    if all_errors:
        for e in all_errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"OK: validated {len(sys.argv) - 1} skill(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
