import argparse
import sys
from collections.abc import Sequence

from luml._skills import run_module

PACK_SKILL = "pack-skill"


def pack_skill_command(argv: Sequence[str]) -> int:
    from luml.artifacts.skill import SkillArtifactError, pack_skill

    command = f"python -m luml {PACK_SKILL}"
    parser = argparse.ArgumentParser(
        prog=command, description="Pack a skill folder into a skill artifact."
    )
    parser.add_argument("folder", help="The skill folder, with its SKILL.md.")
    parser.add_argument(
        "-o", "--output", help="The .luml file to write; default <name>.luml here."
    )
    args = parser.parse_args(argv)
    try:
        reference = pack_skill(args.folder, args.output)
    except (SkillArtifactError, OSError) as error:
        sys.stderr.write(f"{command}: {error}\n")
        return 1
    sys.stdout.write(f"{reference.path}\n")
    return 0


def main(argv: Sequence[str]) -> int:
    if argv and argv[0] == PACK_SKILL:
        return pack_skill_command(argv[1:])
    return run_module("luml", argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
