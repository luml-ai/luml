import argparse
import csv
import json
import sqlite3
import sys
import tarfile
import zipfile
from collections.abc import Sequence
from typing import Any

from luml import inspect
from luml.experiments.backends._exceptions import LumlExperimentsError
from luml.inspect._platform import ARTIFACT_URI, COLLECTION_URI
from luml.inspect._results import DEFAULT_LIMIT
from luml.inspect._source import DEFAULT_DB

_COMMANDS = {
    "list": "List experiments in the local store, newest first.",
    "artifacts": "List artifacts in a remote collection.",
    "lineage": "Show the lineage of a remote artifact.",
    "show": "Summarize an experiment or identify an artifact.",
    "manifest": "Read the artifact manifest.",
    "members": "List artifact members and their sizes in bytes.",
    "params": "List experiment parameters.",
    "metrics": "Summarize final, minimum, maximum and mean metric values.",
    "history": "Read a metric in step buckets.",
    "compare": "Compare parameters and metrics across experiments.",
    "traces": "List trace summaries.",
    "trace": "Show one trace with its spans.",
    "evals": "Read evaluation samples, scores and annotations.",
    "attachments": "List experiment attachments.",
    "attachment": "Read one attachment.",
    "metadata": "Read model metadata.",
    "card": "Read the model card HTML.",
    "preview": "Read the first rows of a dataset chunk.",
    "files": "List files in a skill.",
    "file": "Read one skill file.",
}
_ARTIFACT_ONLY = {"manifest", "members", "metadata", "card", "preview", "files", "file"}
_REMOTE = {"artifacts": COLLECTION_URI, "lineage": ARTIFACT_URI}


def _dict_text(value: dict[str, object], indent: str, nested: bool) -> str:
    # Lists inside a row print only when they have entries, to keep output short.
    fields = []
    lines = []
    for key, item in value.items():
        label = json.dumps(key, ensure_ascii=False)[1:-1]
        if key == "items" and "omitted" in value and isinstance(item, list):
            lines.extend(_text(row, indent, nested=True) for row in item)
        elif key == "omitted" and "items" in value:
            if item or not nested:
                lines.append(f"{item} omitted")
        elif isinstance(item, dict) and "omitted" in item and "items" in item:
            if item["items"] or item["omitted"] or not nested:
                block = _text(item, indent + "  ", nested)
                lines.append(f"{label}\n{indent}  {block}")
        else:
            text = _text(item, indent, nested)
            if isinstance(item, dict):
                text = "{" + text + "}"
            fields.append(f"{label}={text}")
    if fields:
        lines.insert(0, "  ".join(fields))
    return ("\n" + indent).join(lines)


def _text(value: object, indent: str = "", nested: bool = False) -> str:
    if isinstance(value, dict):
        return _dict_text(value, indent, nested)
    if isinstance(value, list):
        return "[" + ", ".join(_text(item) for item in value) + "]"
    if isinstance(value, str) and len(value) > 160:
        start = json.dumps(value[:160], ensure_ascii=False)
        return f"{start}… (+{len(value) - 160} chars)"
    return json.dumps(value, ensure_ascii=False)


def _render(name: str, args: dict[str, Any], result: dict[str, Any]) -> str:
    if name in ("card", "file", "attachment"):
        if result["encoding"] == "base64":
            return f"base64 {result['content']}"
        return result["content"]
    if name == "trace":
        for span in result["items"]:
            span.pop("trace_id", None)
            for annotation in span["annotations"]["items"]:
                annotation.pop("trace_id", None)
    if name == "compare":
        labels = {
            source: str(number)
            for number, source in enumerate(dict.fromkeys(args["sources"]), 1)
        }
        for rows in result.values():
            for row in rows["items"]:
                row["values"] = {labels[k]: v for k, v in row["values"].items()}
        legend = "".join(f"{label} = {source}\n" for source, label in labels.items())
        return legend + _text(result)
    return _text(result)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="luml-inspect",
        description=(
            "Read experiments by ID or artifacts by path or remote URI. "
            f"Remote sources use {ARTIFACT_URI} with luml-sdk[inspect] and "
            "LUML_API_KEY or LUML_WORK_TOKEN. LUML_BASE_URL selects the platform."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Write JSON.")
    subcommands = parser.add_subparsers(dest="command", required=True)
    commands = {
        name: subcommands.add_parser(name, help=description, description=description)
        for name, description in _COMMANDS.items()
    }
    for name, cmd in commands.items():
        cmd.add_argument(
            "--json", action="store_true", default=argparse.SUPPRESS, help="Write JSON."
        )
        if name not in _ARTIFACT_ONLY and name not in _REMOTE:
            cmd.add_argument(
                "--db",
                help=f"Experiment store (default {DEFAULT_DB}).",
                default=DEFAULT_DB,
            )
        if name not in ("card", "file", "attachment"):
            cmd.add_argument(
                "--limit",
                type=int,
                default=DEFAULT_LIMIT,
                help=f"Maximum items per list (default {DEFAULT_LIMIT}).",
            )
        if name not in ("list", "compare"):
            sources = (
                "Artifact path"
                if name in _ARTIFACT_ONLY
                else "Experiment ID, artifact path"
            )
            cmd.add_argument(
                "source", help=_REMOTE.get(name, f"{sources} or {ARTIFACT_URI}.")
            )
    commands["compare"].add_argument(
        "sources", nargs="+", help=f"Experiment IDs, artifact paths or {ARTIFACT_URI}."
    )
    commands["attachment"].add_argument("name")
    commands["file"].add_argument("name")
    commands["history"].add_argument("key")
    commands["history"].add_argument(
        "--level", type=int, help="Bucket width is 4**level steps (default automatic)."
    )
    commands["trace"].add_argument("trace_id")
    commands["evals"].add_argument("--dataset", help="Only this dataset ID.")
    commands["preview"].add_argument(
        "chunk", nargs="?", help="Chunk member path (default first)."
    )

    args = vars(parser.parse_args(argv))
    name = args.pop("command")
    as_json = args.pop("json")
    functions = {"list": "list_experiments", "artifacts": "list_artifacts"}
    read = getattr(inspect, functions.get(name, name))
    try:
        result = read(**args)
        if as_json:
            output = json.dumps(result, ensure_ascii=False, allow_nan=False)
        else:
            output = _render(name, args, result)
    except (
        ValueError,
        OSError,
        RuntimeError,
        OverflowError,
        EOFError,
        ImportError,
        sqlite3.Error,
        LumlExperimentsError,
        tarfile.TarError,
        zipfile.BadZipFile,
        csv.Error,
    ) as error:
        sys.stderr.write(f"luml-inspect: {error}\n")
        return 1
    sys.stdout.write(output + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
