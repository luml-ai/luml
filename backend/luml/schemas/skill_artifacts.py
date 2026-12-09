import re

from luml.infra.exceptions import InvalidSkillArtifactError
from luml.schemas.artifacts import LumlArtifactManifest, Manifest

SKILL_VARIANT = "agent_skills"
SKILL_LAYOUT_REVISION = "1"
SKILL_ENTRY_MEMBER = "skill/SKILL.md"
MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024

_NAME_CHARACTERS = re.compile(r"[a-z0-9-]+")


def check_skill_artifact(
    manifest: LumlArtifactManifest | Manifest, members: list[str]
) -> None:
    """Checks the manifest and the member list of a skill artifact; the platform
    never reads the archive itself."""
    if not isinstance(manifest, LumlArtifactManifest):
        raise InvalidSkillArtifactError("manifest.json is not a LUML manifest")
    _check_manifest(manifest)
    _check_members(members)


def _check_manifest(manifest: LumlArtifactManifest) -> None:
    if manifest.variant != SKILL_VARIANT:
        raise InvalidSkillArtifactError(
            f"manifest.json: variant must be '{SKILL_VARIANT}'"
        )
    _check_name(manifest.name)
    _check_description(manifest.description)
    if manifest.version is not None:
        raise InvalidSkillArtifactError("manifest.json: version must be null")
    if manifest.payload:
        raise InvalidSkillArtifactError("manifest.json: payload must be empty")
    revisions = _layout_revisions(manifest)
    if revisions != {SKILL_LAYOUT_REVISION}:
        raise InvalidSkillArtifactError(
            "manifest.json: producer_tags must hold "
            f"'{manifest.producer_name}::skill:v{SKILL_LAYOUT_REVISION}' "
            "and no other skill layout revision"
        )


def _check_name(name: str | None) -> None:
    if not name or len(name) > MAX_NAME_LENGTH:
        rule = f"the name has 1 to {MAX_NAME_LENGTH} characters"
    elif not _NAME_CHARACTERS.fullmatch(name):
        rule = "the name allows only a-z 0-9 -"
    elif name.startswith("-") or name.endswith("-"):
        rule = "the name has no hyphen at the start or the end"
    elif "--" in name:
        rule = "the name has no '--'"
    else:
        return
    raise InvalidSkillArtifactError(f"manifest.json: {rule}")


def _check_description(description: str | None) -> None:
    if (
        description is None
        or not description.strip()
        or len(description) > MAX_DESCRIPTION_LENGTH
    ):
        raise InvalidSkillArtifactError(
            f"manifest.json: description must be 1 to {MAX_DESCRIPTION_LENGTH} "
            "characters and not only whitespace"
        )


def _layout_revisions(manifest: LumlArtifactManifest) -> set[str]:
    prefix = f"{manifest.producer_name}::skill:v"
    return {
        tag.removeprefix(prefix)
        for tag in manifest.producer_tags
        if tag.startswith(prefix)
    }


def _check_members(members: list[str]) -> None:
    if "manifest.json" not in members:
        raise InvalidSkillArtifactError("the artifact has no manifest.json")
    if SKILL_ENTRY_MEMBER not in members:
        raise InvalidSkillArtifactError(f"the artifact has no {SKILL_ENTRY_MEMBER}")
    for member in members:
        if member.startswith("skill/"):
            _check_skill_path(member)


def _check_skill_path(member: str) -> None:
    parts = member.removeprefix("skill/").split("/")
    if "\\" in member or any(part in {"", ".", ".."} for part in parts):
        raise InvalidSkillArtifactError(
            f"{member}: a path must be relative, with '/' between its parts, "
            "and no part may be '..'"
        )
