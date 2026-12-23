"""Tests for tools/skills/quick_validate.py, package_skill.py, and _agent_skill_metadata wiring."""
from __future__ import annotations

from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS_SKILLS = ROOT / "tools" / "skills"
if str(TOOLS_SKILLS) not in sys.path:
    sys.path.insert(0, str(TOOLS_SKILLS))

import quick_validate
import package_skill
from source.mcp import mcp_server as bird


def test_canonical_skills_all_pass_quick_validate():
    skills_dir = ROOT / "Skills"
    skill_dirs = sorted(p.parent for p in skills_dir.glob("*/SKILL.md"))
    assert len(skill_dirs) >= 3
    for skill_dir in skill_dirs:
        ok, msg = quick_validate.validate_skill(skill_dir)
        assert ok, f"{skill_dir.name} failed quick_validate: {msg}"


def test_crlf_frontmatter_is_valid():
    content = "---\r\nname: demo-skill\r\ndescription: Clean Windows CRLF skill.\r\n---\r\n# Body\r\n"
    ok, msg = quick_validate.validate_skill_frontmatter(content, expected_dir_name="demo-skill")
    assert ok, msg
    meta = bird._agent_skill_metadata("demo-skill/SKILL.md", content)
    assert meta == {
        "name": "demo-skill",
        "description": "Clean Windows CRLF skill.",
        "format": "agent-skills",
    }


def test_unexpected_top_level_key_and_angle_brackets_rejected():
    bad_key = "---\nname: demo-skill\ndescription: Valid desc\ncompatibility: extra\n---\n"
    ok, msg = quick_validate.validate_skill_frontmatter(bad_key)
    assert not ok and "Unexpected key(s)" in msg
    assert bird._agent_skill_metadata("demo-skill/SKILL.md", bad_key) is None

    bad_desc = "---\nname: demo-skill\ndescription: Has <angle> brackets\n---\n"
    ok2, msg2 = quick_validate.validate_skill_frontmatter(bad_desc)
    assert not ok2 and "angle brackets" in msg2
    assert bird._agent_skill_metadata("demo-skill/SKILL.md", bad_desc) is None


def test_package_skill_creates_zip_and_rejects_invalid(tmp_path: Path):
    valid_dir = tmp_path / "good-skill"
    valid_dir.mkdir()
    (valid_dir / "SKILL.md").write_text("---\nname: good-skill\ndescription: Good skill.\n---\n# Hi\n", encoding="utf-8")
    out_dir = tmp_path / "dist"
    zpath = package_skill.package_skill(valid_dir, out_dir)
    assert zpath is not None and zpath.exists()
    with zipfile.ZipFile(zpath) as zf:
        assert "good-skill/SKILL.md" in zf.namelist()

    bad_dir = tmp_path / "bad-skill"
    bad_dir.mkdir()
    (bad_dir / "SKILL.md").write_text("---\nname: bad-skill\ndescription: Bad\ncompatibility: nope\n---\n", encoding="utf-8")
    assert package_skill.package_skill(bad_dir, out_dir) is None
