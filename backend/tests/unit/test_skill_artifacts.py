from typing import Any

import pytest
from luml.infra.exceptions import InvalidSkillArtifactError
from luml.schemas.artifacts import ArtifactType, LumlArtifactManifest
from luml.schemas.collections import (
    CollectionCreateIn,
    CollectionType,
    CollectionTypeFilter,
    is_artifact_type_allowed,
)
from luml.schemas.skill_artifacts import check_skill_artifact
from luml.schemas.tracks import TrackCreateIn

MEMBERS = ["manifest.json", "skill/SKILL.md", "skill/scripts/check.py"]


def _manifest(**overrides: Any) -> LumlArtifactManifest:  # noqa: ANN401
    fields: dict[str, Any] = {
        "artifact_type": "skill",
        "variant": "agent_skills",
        "name": "feature-review",
        "description": "Review a feature table for leakage and drift",
        "version": None,
        "producer_name": "luml.ai",
        "producer_version": "0.7.0",
        "producer_tags": ["luml.ai::skill:v1"],
        "payload": {},
    }
    return LumlArtifactManifest.model_validate(fields | overrides)


def test_accepts_a_skill_artifact() -> None:
    check_skill_artifact(_manifest(), MEMBERS)


def test_accepts_members_outside_skill_and_spaces_in_paths() -> None:
    check_skill_artifact(
        _manifest(),
        [
            *MEMBERS,
            "meta-1.json",
            "meta_artifacts/x/a.txt",
            "skill/assets/Logo final.png",
        ],
    )


def test_accepts_other_producer_tags() -> None:
    check_skill_artifact(
        _manifest(producer_tags=["acme::other:v3", "luml.ai::skill:v1"]), MEMBERS
    )


@pytest.mark.parametrize(
    "name",
    ["feature-review", "a", "x" * 64, "sql-2-style"],
)
def test_accepts_valid_names(name: str) -> None:
    check_skill_artifact(_manifest(name=name), MEMBERS)


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        (None, "1 to 64 characters"),
        ("", "1 to 64 characters"),
        ("x" * 65, "1 to 64 characters"),
        ("Feature_Review", "allows only a-z 0-9 -"),
        ("-review", "no hyphen at the start or the end"),
        ("review-", "no hyphen at the start or the end"),
        ("feature--review", "no '--'"),
    ],
)
def test_refuses_invalid_names(name: str | None, rule: str) -> None:
    with pytest.raises(InvalidSkillArtifactError, match=rule):
        check_skill_artifact(_manifest(name=name), MEMBERS)


@pytest.mark.parametrize("description", [None, "", "   \n", "x" * 1025])
def test_refuses_invalid_descriptions(description: str | None) -> None:
    with pytest.raises(InvalidSkillArtifactError, match="description must be"):
        check_skill_artifact(_manifest(description=description), MEMBERS)


def test_accepts_longest_description() -> None:
    check_skill_artifact(_manifest(description="x" * 1024), MEMBERS)


@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"variant": "default"}, "variant"),
        ({"version": "1"}, "version"),
        ({"payload": {"a": 1}}, "payload"),
        ({"producer_tags": []}, "producer_tags"),
        ({"producer_tags": ["luml.ai::skill:v2"]}, "producer_tags"),
        (
            {"producer_tags": ["luml.ai::skill:v1", "luml.ai::skill:v2"]},
            "producer_tags",
        ),
        ({"producer_tags": ["other::skill:v1"]}, "producer_tags"),
    ],
)
def test_refuses_manifest_breaking_a_rule(overrides: dict[str, Any], rule: str) -> None:
    with pytest.raises(InvalidSkillArtifactError, match=rule):
        check_skill_artifact(_manifest(**overrides), MEMBERS)


@pytest.mark.parametrize(
    "members",
    [
        ["skill/SKILL.md"],
        ["manifest.json", "SKILL.md"],
        ["manifest.json", "skill/skill.md"],
    ],
)
def test_refuses_missing_required_members(members: list[str]) -> None:
    with pytest.raises(InvalidSkillArtifactError, match="has no"):
        check_skill_artifact(_manifest(), members)


@pytest.mark.parametrize(
    "member",
    [
        "skill/../etc/passwd",
        "skill/a/../../b",
        "skill//a",
        "skill/./a",
        "skill/a/",
        "skill/a\\b",
    ],
)
def test_refuses_paths_that_are_not_relative(member: str) -> None:
    with pytest.raises(InvalidSkillArtifactError, match="relative"):
        check_skill_artifact(_manifest(), [*MEMBERS, member])


def test_error_names_the_problem_for_the_user() -> None:
    with pytest.raises(InvalidSkillArtifactError) as error:
        check_skill_artifact(_manifest(name="Feature_Review"), MEMBERS)

    assert error.value.status_code == 400
    assert error.value.message.startswith("Not a skill artifact: ")


@pytest.mark.parametrize(
    ("collection_type", "allowed"),
    [
        (CollectionType.SKILL, True),
        (CollectionType.MIXED, True),
        (CollectionType.MODEL, False),
        (CollectionType.DATASET_EXPERIMENT, False),
    ],
)
def test_skill_collections_and_mixed_take_skills(
    collection_type: CollectionType, allowed: bool
) -> None:
    assert is_artifact_type_allowed(collection_type, "skill") is allowed


@pytest.mark.parametrize("artifact_type", ["model", "dataset", "experiment"])
def test_skill_collection_refuses_other_types(artifact_type: str) -> None:
    assert not is_artifact_type_allowed(CollectionType.SKILL, artifact_type)


def test_skill_tracks_and_collections_can_be_created() -> None:
    track = TrackCreateIn.model_validate({"name": "review", "artifact_type": "skill"})
    collection = CollectionCreateIn.model_validate(
        {"name": "team-skills", "description": "", "type": "skill"}
    )

    assert track.artifact_type == ArtifactType.SKILL
    assert collection.type == CollectionType.SKILL
    assert CollectionTypeFilter("skill") == CollectionTypeFilter.SKILL
