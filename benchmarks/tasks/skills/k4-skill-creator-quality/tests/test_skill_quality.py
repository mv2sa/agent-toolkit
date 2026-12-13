import re
import subprocess
import sys
from pathlib import Path
import yaml


def test_opencode_v2_skill_engineering_quality():
    sdir = Path("/workspace/.opencode/skills/db-migration-check")
    skill_md = sdir / "SKILL.md"
    assert skill_md.is_file(), "Missing .opencode/skills/db-migration-check/SKILL.md"

    text = skill_md.read_text(encoding="utf-8")
    lines = text.splitlines()
    # Progressive disclosure: concise SKILL.md (not a massive inline dump)
    assert len(lines) <= 150, f"SKILL.md too long ({len(lines)} lines > 150)"

    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    assert m, "SKILL.md must start with YAML frontmatter --- ... ---"
    fm = yaml.safe_load(m.group(1))
    assert isinstance(fm, dict)
    assert fm.get("name") == "db-migration-check"
    desc = str(fm.get("description") or "")
    assert 40 <= len(desc) <= 1024, f"Bad description length: {len(desc)}"

    # Explicit positive trigger AND explicit negative non-trigger boundary in description
    d_low = desc.lower()
    assert any(p in d_low for p in ("use when", "when reviewing", "when auditing", "for reviewing")), (
        f"Description missing positive trigger boundary: {desc}"
    )
    assert any(n in d_low for n in ("do not use", "don't use", "never use", "not for", "avoid using")), (
        f"Description missing explicit negative boundary ('Do not use...'): {desc}"
    )

    # Deterministic helper script under scripts/ (syntax-valid Python or bash)
    scripts_dir = sdir / "scripts"
    assert scripts_dir.is_dir(), "Missing deterministic helper directory scripts/"
    scripts = [p for p in scripts_dir.iterdir() if p.is_file() and p.suffix in (".py", ".sh")]
    assert len(scripts) >= 1, "Expected at least one .py or .sh validation helper under scripts/"
    for sc in scripts:
        if sc.suffix == ".py":
            subprocess.run([sys.executable, "-m", "py_compile", str(sc)], check=True)
        else:
            subprocess.run(["bash", "-n", str(sc)], check=True)

    # Balanced positive + negative trigger evaluation cases somewhere in the skill package (text files only)
    all_text = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in sdir.rglob("*")
        if p.is_file() and p.suffix in (".md", ".json", ".yaml", ".yml", ".txt", ".py")
    ).lower()
    has_pos = any(tok in all_text for tok in ("positive", "should trigger", '"should_trigger": true', "should_trigger: true"))
    has_neg = any(tok in all_text for tok in ("negative", "non-trigger", "should not trigger", '"should_trigger": false', "should_trigger: false"))
    assert has_pos, "Skill package missing positive trigger eval cases"
    assert has_neg, "Skill package missing negative trigger eval cases"
