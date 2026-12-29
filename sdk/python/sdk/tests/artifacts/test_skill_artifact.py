import io
import json
import os
import socket
import subprocess
import sys
import tarfile
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from luml import __version__
from luml.__main__ import main
from luml.artifacts.skill import (
    SkillArtifactError,
    SkillFrontMatter,
    SkillReference,
    pack_skill,
    parse_skill_md,
)

SKILL_MD = b"""---
name: feature-review
description: Review a feature table for leakage and drift
---

# Feature review
"""


def _skill_folder(tmp_path: Path, skill_md: bytes = SKILL_MD) -> Path:
    folder = tmp_path / "feature-review"
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(skill_md)
    return folder


def _skill_md(name: str = "feature-review", description: str = "Review it") -> bytes:
    return f"---\nname: {name}\ndescription: {description}\n---\nBody\n".encode()


def _manifest(**overrides: Any) -> dict[str, Any]:  # noqa: ANN401
    manifest: dict[str, Any] = {
        "artifact_type": "skill",
        "variant": "agent_skills",
        "name": "feature-review",
        "description": "Review it",
        "version": None,
        "producer_name": "luml.ai",
        "producer_version": "0.7.0",
        "producer_tags": ["luml.ai::skill:v1"],
        "payload": {},
    }
    return manifest | overrides


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    tar.addfile(info, fileobj=io.BytesIO(data))


def _artifact(
    tmp_path: Path,
    manifest: dict[str, Any] | None = None,
    members: dict[str, bytes] | None = None,
    extra: list[tarfile.TarInfo] | None = None,
) -> SkillReference:
    path = tmp_path / "hand-built.luml"
    with tarfile.open(path, "w") as tar:
        _add(tar, "manifest.json", json.dumps(manifest or _manifest()).encode())
        for name, data in (members or {"skill/SKILL.md": _skill_md()}).items():
            _add(tar, name, data)
        for info in extra or []:
            tar.addfile(info)
    return SkillReference(str(path))


def _member_names(path: str) -> list[str]:
    with tarfile.open(path) as tar:
        return tar.getnames()


def _member_bytes(path: str, name: str) -> bytes:
    with tarfile.open(path) as tar:
        extracted = tar.extractfile(name)
        assert extracted is not None
        return extracted.read()


def test_pack_writes_manifest_first_and_the_skill_under_skill(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    (folder / "references").mkdir()
    (folder / "references" / "checks.md").write_text("checks")

    reference = pack_skill(folder, tmp_path / "out.luml")

    assert _member_names(reference.path) == [
        "manifest.json",
        "skill/SKILL.md",
        "skill/references/checks.md",
    ]
    assert json.loads(_member_bytes(reference.path, "manifest.json")) == {
        "artifact_type": "skill",
        "variant": "agent_skills",
        "name": "feature-review",
        "description": "Review a feature table for leakage and drift",
        "version": None,
        "producer_name": "luml.ai",
        "producer_version": __version__,
        "producer_tags": ["luml.ai::skill:v1"],
        "payload": {},
    }
    assert reference.check() == SkillFrontMatter(
        "feature-review", "Review a feature table for leakage and drift"
    )
    assert reference.validate()


def test_pack_defaults_to_name_in_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _skill_folder(tmp_path)
    monkeypatch.chdir(tmp_path)

    reference = pack_skill(folder)

    assert reference.path == str(tmp_path / "feature-review.luml")


def test_pack_inside_the_folder_leaves_out_the_previous_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _skill_folder(tmp_path)
    monkeypatch.chdir(folder)

    pack_skill(".")
    reference = pack_skill(".")

    assert _member_names(reference.path) == ["manifest.json", "skill/SKILL.md"]


def test_pack_keeps_dotfiles_and_leaves_out_git_pycache_ds_store(
    tmp_path: Path,
) -> None:
    folder = _skill_folder(tmp_path)
    (folder / ".env.example").write_text("A=1")
    (folder / ".config").mkdir()
    (folder / ".config" / "x.yaml").write_text("x: 1")
    for excluded in (".git", "__pycache__", "nested/__pycache__"):
        (folder / excluded).mkdir(parents=True)
        (folder / excluded / "file").write_text("left out")
    (folder / ".DS_Store").write_bytes(b"\0")
    (folder / "nested" / ".DS_Store").write_bytes(b"\0")

    reference = pack_skill(folder, tmp_path / "out.luml")

    assert _member_names(reference.path) == [
        "manifest.json",
        "skill/SKILL.md",
        "skill/.config/x.yaml",
        "skill/.env.example",
    ]


def test_pack_keeps_owner_execute_bit(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    script = folder / "run.sh"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o744)
    (folder / "data.txt").write_text("x")
    (folder / "data.txt").chmod(0o666)

    reference = pack_skill(folder, tmp_path / "out.luml")

    with tarfile.open(reference.path) as tar:
        assert tar.getmember("skill/run.sh").mode == 0o755
        assert tar.getmember("skill/data.txt").mode == 0o644
        assert tar.getmember("skill/SKILL.md").mode == 0o644


def test_pack_accepts_spaces_in_names_and_streams_large_files(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    (folder / "assets").mkdir()
    (folder / "assets" / "Logo final.png").write_bytes(b"\x89PNG")
    with open(folder / "assets" / "large.bin", "wb") as large:
        large.truncate(300 * 1024 * 1024)

    tracemalloc.start()
    try:
        reference = pack_skill(folder, tmp_path / "out.luml")
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert peak < 32 * 1024 * 1024
    with tarfile.open(reference.path) as tar:
        assert tar.getmember("skill/assets/Logo final.png").size == 4
        assert tar.getmember("skill/assets/large.bin").size == 300 * 1024 * 1024
    assert reference.validate()
    os.remove(reference.path)


def test_pack_leaves_other_fields_byte_identical(tmp_path: Path) -> None:
    skill_md = (
        b"---\n"
        b"name: feature-review\n"
        b"description: Review a feature table\n"
        b"allowed-tools:\n"
        b"  - Read\n"
        b"  - Bash(git diff:*)\n"
        b"x-undocumented: {nested: [1, 2]}\n"
        b"---\n"
        b"Body\n"
    )
    folder = _skill_folder(tmp_path, skill_md)

    reference = pack_skill(folder, tmp_path / "out.luml")

    assert _member_bytes(reference.path, "skill/SKILL.md") == skill_md
    assert reference.validate()


def test_pack_refuses_a_link(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    (folder / "assets").mkdir()
    (folder / "assets" / "link.md").symlink_to(folder / "SKILL.md")

    with pytest.raises(SkillArtifactError, match="assets/link.md: links are refused"):
        pack_skill(folder, tmp_path / "out.luml")
    assert not (tmp_path / "out.luml").exists()


def test_pack_refuses_a_linked_folder(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    (folder / "assets").symlink_to(tmp_path / "elsewhere")

    with pytest.raises(SkillArtifactError, match="assets: links are refused"):
        pack_skill(folder, tmp_path / "out.luml")


def test_pack_refuses_a_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _skill_folder(tmp_path)
    monkeypatch.chdir(folder)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind("agent.sock")
        with pytest.raises(
            SkillArtifactError, match="agent.sock: only regular files are allowed"
        ):
            pack_skill(folder, tmp_path / "out.luml")


def test_pack_refuses_a_backslash_in_a_name(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    (folder / "a\\b.md").write_text("x")

    with pytest.raises(SkillArtifactError, match="a path must use /"):
        pack_skill(folder, tmp_path / "out.luml")


def test_pack_refuses_a_folder_without_skill_md(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()

    with pytest.raises(SkillArtifactError, match="SKILL.md: the folder has no"):
        pack_skill(tmp_path / "empty", tmp_path / "out.luml")


def test_pack_refuses_a_bad_name(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path, _skill_md(name="Feature_Review"))

    with pytest.raises(
        SkillArtifactError, match="^SKILL.md: the name allows only a-z 0-9 -$"
    ):
        pack_skill(folder, tmp_path / "out.luml")
    assert not (tmp_path / "out.luml").exists()


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("-review", "must not start or end with a hyphen"),
        ("review-", "must not start or end with a hyphen"),
        ("feature--review", "must not contain --"),
        ("a" * 65, "must have 1 to 64 characters"),
        ("''", "must have 1 to 64 characters"),
        ("123", "the name must be text"),
        ("Review", "allows only a-z 0-9 -"),
    ],
)
def test_name_rules(name: str, rule: str) -> None:
    with pytest.raises(SkillArtifactError, match=rule):
        parse_skill_md(_skill_md(name=name))


@pytest.mark.parametrize("name", ["a", "a" * 64, "feature-review-2", "0-9"])
def test_valid_names(name: str) -> None:
    assert parse_skill_md(_skill_md(name=name)).name == name


@pytest.mark.parametrize(
    ("description", "rule"),
    [
        ("''", "must have 1 to 1024 characters"),
        ("'   '", "must not be only whitespace"),
        ("x" * 1025, "must have 1 to 1024 characters"),
        ("[a, b]", "the description must be text"),
    ],
)
def test_description_rules(description: str, rule: str) -> None:
    with pytest.raises(SkillArtifactError, match=rule):
        parse_skill_md(_skill_md(description=description))


def test_description_of_1024_characters() -> None:
    assert len(parse_skill_md(_skill_md(description="x" * 1024)).description) == 1024


@pytest.mark.parametrize(
    ("content", "rule"),
    [
        (b"name: a\ndescription: b\n", "must start with a --- line"),
        (b"---\nname: a\ndescription: b\n", "must end with a --- line"),
        (b"---\n- a\n- b\n---\n", "must be a YAML mapping"),
        (b"---\n---\n", "must be a YAML mapping"),
        (b"---\nname: [a\n---\n", "not valid YAML"),
        (b"---\nname: caf\xe9\ndescription: b\n---\n", "must be UTF-8"),
        (b"---\ndescription: b\n---\n", "the name is missing"),
        (b"---\nname: a\n---\n", "the description is missing"),
    ],
)
def test_front_matter_rules(content: bytes, rule: str) -> None:
    with pytest.raises(SkillArtifactError, match=f"^SKILL.md: .*{rule}"):
        parse_skill_md(content)


def test_front_matter_with_crlf_lines() -> None:
    content = b"---\r\nname: a\r\ndescription: b\r\n---\r\nBody\r\n"
    assert parse_skill_md(content) == SkillFrontMatter("a", "b")


def test_reader_accepts_a_meta_member_next_to_skill(tmp_path: Path) -> None:
    reference = _artifact(
        tmp_path,
        members={"skill/SKILL.md": _skill_md(), "meta-1.json": b"[]"},
    )

    assert reference.check() == SkillFrontMatter("feature-review", "Review it")


def test_reader_accepts_appended_metadata(tmp_path: Path) -> None:
    reference = pack_skill(_skill_folder(tmp_path), tmp_path / "out.luml")

    reference._append_metadata(None, ["tag"], {"k": "v"}, [])

    assert any(name.startswith("meta-") for name in _member_names(reference.path))
    assert reference.validate()


def test_reader_accepts_directory_members(tmp_path: Path) -> None:
    directory = tarfile.TarInfo("skill/assets")
    directory.type = tarfile.DIRTYPE
    reference = _artifact(tmp_path, extra=[directory])

    assert reference.validate()


def test_reader_refuses_names_that_differ(tmp_path: Path) -> None:
    reference = _artifact(
        tmp_path, members={"skill/SKILL.md": _skill_md(name="feature-check")}
    )

    with pytest.raises(SkillArtifactError, match="the name 'feature-review' differs"):
        reference.check()
    assert not reference.validate()


def test_reader_refuses_descriptions_that_differ(tmp_path: Path) -> None:
    reference = _artifact(tmp_path, manifest=_manifest(description="Other"))

    with pytest.raises(SkillArtifactError, match="the description differs"):
        reference.check()


@pytest.mark.parametrize(
    ("member_type", "rule"),
    [
        (tarfile.SYMTYPE, "links are refused"),
        (tarfile.LNKTYPE, "links are refused"),
        (tarfile.CHRTYPE, "only regular files are allowed"),
        (tarfile.FIFOTYPE, "only regular files are allowed"),
    ],
)
def test_reader_refuses_links_and_devices(
    tmp_path: Path, member_type: bytes, rule: str
) -> None:
    member = tarfile.TarInfo("skill/assets/x")
    member.type = member_type
    member.linkname = "../../etc/passwd"

    with pytest.raises(SkillArtifactError, match=f"skill/assets/x: {rule}"):
        _artifact(tmp_path, extra=[member]).check()


@pytest.mark.parametrize(
    "name",
    ["skill/../evil.sh", "skill/a/../../evil.sh", "skill/./a", "skill/a\\b"],
)
def test_reader_refuses_bad_paths(tmp_path: Path, name: str) -> None:
    reference = _artifact(tmp_path, members={"skill/SKILL.md": _skill_md(), name: b"x"})

    with pytest.raises(SkillArtifactError, match="a path must"):
        reference.check()


def test_reader_refuses_a_duplicate_member(tmp_path: Path) -> None:
    path = tmp_path / "dup.luml"
    with tarfile.open(path, "w") as tar:
        _add(tar, "manifest.json", json.dumps(_manifest()).encode())
        _add(tar, "skill/SKILL.md", _skill_md())
        _add(tar, "skill/SKILL.md", _skill_md(name="other"))

    with pytest.raises(SkillArtifactError, match="appears twice"):
        SkillReference(str(path)).check()


@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"artifact_type": "model"}, 'the artifact_type must be "skill"'),
        ({"variant": "default"}, 'the variant must be "agent_skills"'),
        ({"version": "1"}, "the version must be null"),
        ({"payload": {"x": 1}}, "the payload must be {}"),
        ({"producer_tags": []}, "the producer_tags must hold luml.ai::skill:v1"),
        (
            {"producer_tags": ["luml.ai::skill:v1", "luml.ai::skill:v2"]},
            "unknown skill artifact revision luml.ai::skill:v2",
        ),
        ({"producer_tags": ["luml.ai::skill:v2"]}, "must hold luml.ai::skill:v1"),
        ({"producer_version": None}, "not a valid manifest"),
    ],
)
def test_reader_refuses_manifest_values(
    tmp_path: Path, overrides: dict[str, Any], rule: str
) -> None:
    reference = _artifact(tmp_path, manifest=_manifest(**overrides))

    with pytest.raises(SkillArtifactError, match=f"^manifest.json: .*{rule}"):
        reference.check()


def test_reader_accepts_another_producer_and_unrelated_tags(tmp_path: Path) -> None:
    reference = _artifact(
        tmp_path,
        manifest=_manifest(
            producer_name="acme",
            producer_tags=["acme::skill:v1", "luml.ai::skill:v2", "acme::other:v9"],
        ),
    )

    assert reference.validate()


def test_reader_refuses_missing_members(tmp_path: Path) -> None:
    reference = _artifact(tmp_path, members={"skill/other.md": b"x"})

    with pytest.raises(SkillArtifactError, match="skill/SKILL.md: the member is"):
        reference.check()


def test_reader_checks_skill_md_front_matter(tmp_path: Path) -> None:
    reference = _artifact(tmp_path, members={"skill/SKILL.md": b"no front matter"})

    with pytest.raises(SkillArtifactError, match="^skill/SKILL.md: the file must"):
        reference.check()


def test_reader_refuses_a_compressed_archive(tmp_path: Path) -> None:
    path = tmp_path / "compressed.luml"
    with tarfile.open(path, "w:gz") as tar:
        _add(tar, "manifest.json", json.dumps(_manifest()).encode())
        _add(tar, "skill/SKILL.md", _skill_md())

    with pytest.raises(SkillArtifactError, match="not an uncompressed tar archive"):
        SkillReference(str(path)).check()


def test_reader_manifest_model(tmp_path: Path) -> None:
    manifest = _artifact(tmp_path).get_manifest()

    assert manifest.artifact_type == "skill"
    assert manifest.payload == {}


def test_cli_packs_into_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    folder = _skill_folder(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert main(["pack-skill", str(folder)]) == 0

    output = tmp_path / "feature-review.luml"
    assert capsys.readouterr().out == f"{output}\n"
    assert SkillReference(str(output)).validate()


def test_cli_writes_to_output(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    folder = _skill_folder(tmp_path)
    output = tmp_path / "dist" / "x.luml"
    output.parent.mkdir()

    assert main(["pack-skill", str(folder), "-o", str(output)]) == 0
    assert capsys.readouterr().out == f"{output}\n"


def test_cli_reports_a_refused_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    folder = _skill_folder(tmp_path, _skill_md(name="Feature_Review"))

    assert main(["pack-skill", str(folder), "-o", str(tmp_path / "x.luml")]) == 1

    assert capsys.readouterr().err == (
        "python -m luml pack-skill: SKILL.md: the name allows only a-z 0-9 -\n"
    )


def test_cli_reports_a_missing_output_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    folder = _skill_folder(tmp_path)

    assert main(["pack-skill", str(folder), "-o", str(tmp_path / "no/x.luml")]) == 1
    assert capsys.readouterr().err.startswith("python -m luml pack-skill: ")


def test_module_dispatches_pack_skill_and_skills(tmp_path: Path) -> None:
    folder = _skill_folder(tmp_path)
    packed = subprocess.run(
        [sys.executable, "-m", "luml", "pack-skill", str(folder)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    skills = subprocess.run(
        [sys.executable, "-m", "luml", "skills", "list"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert packed.returncode == 0, packed.stderr
    assert packed.stdout.strip() == str(tmp_path / "feature-review.luml")
    assert skills.returncode == 0, skills.stderr
