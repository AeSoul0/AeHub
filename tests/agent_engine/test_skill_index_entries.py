"""
@file tests/agent_engine/test_skill_index_entries.py
@description No cap on imported skills, and none unseen (roadmap point 10,
ADR-109).

- the skill index holds one entry per imported skill, and k counts tools;
- a skill far down the list is still found by meaning when no word of the
  task matches: the embedder cuts a text at 256 tokens, so one long text
  of every skill hid all but the first few;
- the model sees the names, never the descriptions, in its tool list;
  find_skill returns names with descriptions as untrusted output and comes
  with use_skill;
- past the enum's budget use_skill takes any enabled name, and says how to
  find one when the name is wrong.
"""

from __future__ import annotations

import asyncio
import math
import re
from typing import Any, Dict, List

import pytest

from app.agent_engine import tool_selection
from app.agent_engine.tool_selection import select_tools, selection_status
from app.skills import imported_skills
from app.skills.base import BaseSkill, RiskLevel, SkillMetadata, ToolMetadata
from app.skills.registry import SkillRegistry

SUBJECTS = (
    "spreadsheet slides invoice contract poem recipe workout budget resume newsletter changelog podcast "
    "thumbnail logo palette regex docker latex markdown calendar meeting interview onboarding policy"
).split()


class Builtins(BaseSkill):
    """Twelve tools of their own, more than k."""

    NAMES = [f"builtin_{number}" for number in range(12)]

    @property
    def metadata(self) -> SkillMetadata:
        return SkillMetadata(name="builtins", description="Tools of the test.")

    @property
    def tools(self):
        def tool(name: str):
            def run(**_: Any) -> str:
                return name

            run.__name__ = name
            return run

        return [tool(name) for name in self.NAMES]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        return {
            name: ToolMetadata(
                name=name,
                description=f"Look after the {word} of the computer.",
                risk_level=RiskLevel.LOW,
                examples=[word],
            )
            for name, word in zip(
                self.NAMES,
                "timer clock screen volume wifi battery printer mouse keyboard fan disk window".split(),
                strict=True,
            )
        }


def _skills(count: int) -> Dict[str, Any]:
    skills = {}
    for number in range(count):
        subject = SUBJECTS[number % len(SUBJECTS)]
        skills[f"skill-{number:03d}"] = (
            f"Guidance to prepare a {subject} for the user: steps, templates and the checks "
            f"a careful {subject} needs before it is shared with anyone else.",
            f"# Skill {number}\nWork on the {subject}.",
        )
    return skills


# A word only one skill's description has, far down the list.
SPECIAL = ("skill-287", "Plan a sailing trip: tides, harbours, the crew's watches and the weather at sea.")


class MeaningEmbedder:
    """
    An embedder that knows a few meanings across languages and, like the
    real one (all-MiniLM-L6-v2), reads only the first 256 tokens of a text.
    """

    name = "meaning-test"
    MEANINGS = {"sailing": 0, "harbours": 0, "tides": 0, "barca": 0, "vela": 0, "timer": 1, "clock": 2, "screen": 3}

    def embed(self, text: str) -> List[float]:
        vector = [0.0] * 8
        for word in re.findall(r"\w+", text.lower())[:256]:
            if word in self.MEANINGS:
                vector[self.MEANINGS[word]] += 1.0
        vector[7] += 0.01
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector]


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("AEHUB_SKILL_INDEX_PATH", str(tmp_path / "index.sqlite3"))
    monkeypatch.setenv("AEHUB_TOOL_SELECTION", "on")
    monkeypatch.setenv("AEHUB_TOOL_TOP_K", "6")
    monkeypatch.setattr(tool_selection, "_indexes", {})
    monkeypatch.setattr(tool_selection, "disabled_tools", lambda: set())
    registry = SkillRegistry()
    registry.register_skill(Builtins())
    registry.register_skill(imported_skills.get_skill())
    yield registry
    imported_skills.get_skill().load({})


def _load(registry: SkillRegistry, skills: Dict[str, Any]) -> None:
    imported_skills.get_skill().load(skills)
    registry.refresh_skill(imported_skills.SKILL_NAME)


def test_one_entry_per_skill_and_k_counts_tools(registry):
    _load(registry, _skills(300))

    documents = tool_selection._documents(registry)
    entries = [name for name, _ in documents if name.startswith("use_skill#")]
    assert len(entries) == 300
    # Twelve tools, use_skill and find_skill: the entries are not tools.
    assert selection_status(registry)["tools"] == 14

    picked = select_tools(registry, "prepare my invoice before I send it")
    assert picked is not None and "use_skill" in picked and "find_skill" in picked
    # The entries of one tool never fill the k places of the others.
    assert len(set(picked) - set(tool_selection.ALWAYS_TOOLS)) <= tool_selection.top_k() + 1


def test_a_skill_far_down_the_list_is_found_by_meaning(registry, monkeypatch):
    from app.memory import embeddings

    monkeypatch.setattr(embeddings, "get_embedder", lambda: MeaningEmbedder())
    monkeypatch.setattr(tool_selection, "_TOOL_VECTORS", tool_selection.VectorCache())
    skills = _skills(300)
    skills[SPECIAL[0]] = (SPECIAL[1], "# Sailing")
    _load(registry, skills)

    # Only "timer" is a word of a tool; the sailing skill is found by
    # meaning alone (no word of the task is in its description).
    picked = select_tools(registry, "organizza una gita in barca a vela e metti un timer")
    assert picked is not None and "builtin_0" in picked and "use_skill" in picked

    # One text of every skill, as before: the special skill lies past the
    # 256 tokens the embedder reads, so meaning found nothing.
    whole = " ".join(f"{name} {description}" for name, (description, _) in sorted(skills.items()))
    assert "sailing" in whole.lower()
    assert MeaningEmbedder().embed(whole)[0] == 0.0


def test_the_model_sees_names_and_finds_by_description(registry):
    skills = _skills(40)
    skills[SPECIAL[0]] = (SPECIAL[1], "# Sailing\nCheck the tides first.")
    _load(registry, skills)

    reading = registry.get_tool_metadata("use_skill")
    search = registry.get_tool_metadata("find_skill")
    assert reading is not None and search is not None
    assert reading.input_schema["properties"]["name"]["enum"] == sorted(skills)
    # Third-party descriptions never enter the model's tool list.
    assert "sailing" not in reading.description.lower() and "sailing" not in search.description.lower()
    assert "41 skills" in reading.description
    assert search.untrusted_output is True and search.risk_level == RiskLevel.LOW

    found = asyncio.run(imported_skills.find_skill("a sailing trip with the crew"))
    assert found.splitlines()[0].startswith("- skill-287: Plan a sailing trip")
    assert len(found.splitlines()) <= imported_skills.FIND_LIMIT
    assert asyncio.run(imported_skills.use_skill("skill-287")).startswith("# Sailing")

    nothing = asyncio.run(imported_skills.find_skill("quantum chromodynamics"))
    assert nothing.startswith("No enabled skill matches") and "41 skills" in nothing


def test_past_the_budget_any_enabled_name_is_taken(registry):
    skills = {
        f"a-long-skill-name-number-{number:04d}-for-the-budget": value
        for number, value in enumerate(_skills(200).values())
    }
    _load(registry, skills)

    reading = registry.get_tool_metadata("use_skill")
    assert reading is not None
    assert "enum" not in reading.input_schema["properties"]["name"]
    assert "find_skill" in reading.input_schema["properties"]["name"]["description"]

    last = sorted(skills)[-1]
    assert asyncio.run(imported_skills.use_skill(last)).startswith("# Skill")
    with pytest.raises(ValueError, match="find_skill searches them"):
        asyncio.run(imported_skills.use_skill("not-a-skill"))


def test_long_descriptions_are_cut_in_the_answer(registry):
    _load(registry, {"long-one": ("Budget " + "word " * 200, "# Long")})
    found = asyncio.run(imported_skills.find_skill("budget"))
    assert found.startswith("- long-one: Budget") and found.endswith("…")
    assert len(found) <= len("- long-one: ") + imported_skills.LINE_CHARS


def test_no_skill_on_no_tool(registry):
    _load(registry, {})
    names = registry.get_registered_tool_names()
    assert "use_skill" not in names and "find_skill" not in names
    assert not [name for name, _ in tool_selection._documents(registry) if "#" in name]
