"""TDD RED for ResearchOS per-activity skill selection — Plan02 Task4."""

from agent.skill_commands import primary_session_protocol, select_research_skill


def test_activity_selects_experiment_skill_without_replacing_protocol() -> None:
    selection = select_research_skill("experiment", override=None)
    assert selection == "researchos-experiments"
    assert primary_session_protocol("primary-1") == "researchos-protocol"


def test_intake_maps_to_protocol() -> None:
    assert select_research_skill("intake", override=None) == "researchos-protocol"


def test_literature_maps_to_literature_skill() -> None:
    assert select_research_skill("literature", override=None) == "researchos-literature"


def test_review_maps_to_review_skill() -> None:
    assert select_research_skill("review", override=None) == "researchos-review"


def test_experiment_maps_to_experiments_skill() -> None:
    assert select_research_skill("experiment", override=None) == "researchos-experiments"


def test_override_honored_regardless_of_activity() -> None:
    assert select_research_skill("experiment", override="custom-skill") == "custom-skill"
    assert select_research_skill("literature", override="custom-skill") == "custom-skill"
    assert select_research_skill("intake", override="custom-skill") == "custom-skill"
    assert select_research_skill("review", override="custom-skill") == "custom-skill"


def test_override_stripped() -> None:
    assert select_research_skill("experiment", override="  custom-skill  ") == "custom-skill"


def test_override_empty_or_whitespace_falls_back_to_activity() -> None:
    assert select_research_skill("literature", override="") == "researchos-literature"
    assert select_research_skill("experiment", override="   ") == "researchos-experiments"
    assert select_research_skill("review", override="") == "researchos-review"
    assert select_research_skill("intake", override="   ") == "researchos-protocol"


def test_override_none_maps_to_activity_skill() -> None:
    assert select_research_skill("literature", None) == "researchos-literature"
    assert select_research_skill("intake", None) == "researchos-protocol"
    assert select_research_skill("experiment", None) == "researchos-experiments"
    assert select_research_skill("review", None) == "researchos-review"


def test_selector_does_not_mutate_cached_protocol() -> None:
    """Per-turn selection must add turn-scoped instruction, not mutate cached prompt.

    The stable protocol for the primary session must remain fixed regardless
    of how many times the selector is invoked with different activities or
    overrides. This protects prompt-cache prefix stability.
    """
    before = primary_session_protocol("primary-1")
    assert before == "researchos-protocol"

    # Exercise selector with different activities and overrides
    assert select_research_skill("literature", override=None) == "researchos-literature"
    assert primary_session_protocol("primary-1") == "researchos-protocol"

    assert select_research_skill("experiment", override=None) == "researchos-experiments"
    assert primary_session_protocol("primary-1") == "researchos-protocol"

    assert select_research_skill("review", override="custom-override") == "custom-override"
    assert primary_session_protocol("primary-1") == "researchos-protocol"

    # Different session id should also return the stable protocol
    assert primary_session_protocol("primary-2") == "researchos-protocol"
    assert primary_session_protocol("any-session") == "researchos-protocol"

    # After many selections protocol unchanged
    select_research_skill("intake", override=None)
    select_research_skill("literature", override="x")
    assert primary_session_protocol("primary-1") == "researchos-protocol"


def test_primary_session_protocol_always_protocol() -> None:
    for sid in ["primary-1", "primary-2", "side-1", "", "unknown"]:
        assert primary_session_protocol(sid) == "researchos-protocol"
