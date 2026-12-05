"""The skill store the repository ships (skills-store/): it reads through the real store reader, every skill in it
may be added to a home library, the index and the folders match, and every tool a skill names is one Logos agents
really have."""
from __future__ import annotations

import json
import re
from pathlib import Path

from gateway import skills_library as sl
from gateway import skills_store as st
from gateway.web_service import Filter

REPO = Path(__file__).resolve().parents[2]
STORE = REPO / "skills-store"


def test_the_store_reads_and_every_skill_in_it_may_be_added():
    cat = st.Catalogue(str(STORE))
    index = cat.index()
    assert index["name"] == "Logos skills" and index["skipped"] == 0 and len(index["skills"]) >= 8
    for s in index["skills"]:
        text = cat.text(s["slug"])
        assert sl.screen(text, Filter([])) == [], s["slug"]
        head = sl.front_matter(text)
        assert head["name"] == s["slug"] and head["description"] == s["description"], s["slug"]
        assert s["icon"] and s["author"] == "Logos" and s["version"] and s["updated"], s["slug"]
        assert s["category"] != st.OTHER, s["slug"]
        assert st.warnings(text) == [], (s["slug"], st.warnings(text))      # nothing for a person to look twice at
        assert len(text) < 4000, s["slug"]                                   # short enough to read before adding


def test_the_index_and_the_folders_match():
    rows = json.loads((STORE / "index.json").read_text(encoding="utf-8"))["skills"]
    slugs = [r["slug"] for r in rows]
    assert len(slugs) == len(set(slugs))
    folders = sorted(p.name for p in (STORE / "skills").iterdir())
    assert sorted(slugs) == folders
    for slug in folders:
        assert [p.name for p in (STORE / "skills" / slug).iterdir()] == ["SKILL.md"], slug


def test_every_tool_a_skill_names_is_one_the_agents_have():
    """A skill only names tools the agents' rules (souls/_shared) describe: never one that does not exist."""
    known = "\n".join(p.read_text(encoding="utf-8") for p in (REPO / "souls" / "_shared").glob("*.md"))
    for md in (STORE / "skills").glob("*/SKILL.md"):
        for name in re.findall(r"`([a-z]+_[a-z_]+)`", md.read_text(encoding="utf-8")):
            assert f"`{name}`" in known, (md.parent.name, name)


def test_no_personal_names_in_the_store():
    """Generic skills: a name in one would be blocked in a home where someone has that name."""
    words = {"alex", "sam"}
    for md in (STORE / "skills").glob("*/SKILL.md"):
        found = {w for w in re.findall(r"[a-z]+", md.read_text(encoding="utf-8").lower())} & words
        assert not found, (md.parent.name, found)
