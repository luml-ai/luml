import json
import math
import os
import re
import signal
import sys
import time
from collections.abc import Iterator
from importlib.metadata import version
from pathlib import Path
from typing import TextIO
from uuid import uuid4

from pydantic import Field, JsonValue, TypeAdapter, ValidationError

from luml_runner_protocol import Asked, Payload, Run, Start, Tags, Text
from luml_session_runner.files import emit, publish, read_inputs, wait_for
from luml_session_runner.redaction import Redactor


class MeasurementConfig(Payload):
    run_command: Text
    metric: Text
    higher_is_better: bool = Field(strict=True)


def baseline_config(
    overrides: dict[str, JsonValue], report: dict[str, JsonValue]
) -> MeasurementConfig:
    path = Path(".prisma.json")
    if path.is_file():
        stored = MeasurementConfig.model_validate_json(path.read_bytes()).model_dump()
    else:
        stored = {
            "run_command": report.get("run_command", "python train.py"),
            "metric": report.get("metric", "val_accuracy"),
            "higher_is_better": report.get("higher_is_better", True),
        }
    values = {name: value for name, value in overrides.items() if value is not None}
    effective = MeasurementConfig.model_validate(stored | values)
    if not path.is_file():
        publish(path, effective.model_dump_json())
    return effective


class Step(Payload):
    delay: float = Field(default=2, ge=0, strict=True)
    output: str = ""
    ask: Asked | None = None
    fail: Text | None = None
    silent: bool = False


class Scenario(Payload):
    match: Tags = Field(default_factory=dict)
    steps: list[Step] = Field(
        default_factory=lambda: [Step(output="Starting work"), Step(output="Finished")]
    )
    report: JsonValue = None
    repository_config: MeasurementConfig | None = None
    bad_reports: int = Field(default=0, ge=0, strict=True)
    # Each turn plays its step and ends without writing a report.
    unreported_turns: list[Step] = Field(default_factory=list)
    never_confirm_stop: bool = False
    forget: bool = False


def script(message: Start | Run) -> Scenario:
    path = os.getenv("LUML_MOCK_SCENARIOS")
    if path:
        rules = TypeAdapter(list[Scenario]).validate_json(Path(path).read_bytes())
        tags = message.context.get("prisma", {})
        for rule in rules:
            if all(k in tags and tags[k] == v for k, v in rule.match.items()):
                return rule
    return Scenario()


def command(folder: Path) -> list[str]:
    return [sys.executable, "-P", "-m", "luml_session_runner.scripted", str(folder)]


def session_report(message: Start, scenario: Scenario) -> JsonValue:
    example = message.report_schema.examples[0]
    scripted = "report" in scenario.model_fields_set
    result = scenario.report if scripted else example
    if not isinstance(result, dict):
        return result
    tags = message.context.get("prisma", {})
    overrides = tags.get("measurement")
    if isinstance(overrides, dict):
        # A scenario may deliberately submit a malformed final report.
        if scripted and isinstance(example, dict) and "run_command" in example:
            try:
                MeasurementConfig.model_validate(
                    {name: result.get(name) for name in MeasurementConfig.model_fields}
                )
            except ValidationError:
                return result
        config = baseline_config(overrides, result)
        if isinstance(example, dict) and "run_command" in example:
            return {**result, **config.model_dump(mode="json")}
    width = tags.get("branches")
    proposals = result.get("proposals")
    if not scripted and isinstance(width, int) and isinstance(proposals, list):
        if not 0 < width <= 200:
            raise ValueError("Invalid fork width")
        ideas = proposals[:width]
        ideas.extend(f"Explore variation {n + 1}" for n in range(len(ideas), width))
        return {**result, "proposals": ideas}
    return result


TERMINAL_FORMAT = re.compile(r"(?:\x1b\[|\x9b)[0-9;:]*[mK]")
RUNNER_LINE = re.compile(r"\[runner \d\d:\d\d:\d\d\] ")
MEASUREMENT_BLOCK = 64 * 1024


def command_blocks(output: TextIO, skip: int) -> Iterator[str]:
    first = True
    ignored = False
    while block := output.readline(MEASUREMENT_BLOCK):
        if first:
            ignored = RUNNER_LINE.match(block) is not None
            if skip and not ignored:
                skip -= 1
                ignored = True
        first = block.endswith("\n")
        if not ignored:
            yield block
    if not first and not ignored:
        yield "\n"


def measurement(output: TextIO, metric: str, *, skip: int = 0) -> float:
    pattern = re.compile(
        rf"(?:^|\s){re.escape(metric)}(?P<separator>\s*[:=]\s*|\s+)"
        r"(?:(?P<number>[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
        r"|(?i:nan|inf(?:inity)?)))(?=\s)|(?P<partial>\S*)\Z)"
    )
    last: float | None = None
    tail = ""
    found = False
    overlap = len(metric) + MEASUREMENT_BLOCK
    for block in command_blocks(output, skip):
        if not found:
            line = tail + block
            if "\x1b" in line or "\x9b" in line:
                line = TERMINAL_FORMAT.sub("", line)
            if metric in line and (match := pattern.search(line)):
                if match["number"] is not None:
                    last = float(match["number"])
                    found = True
                elif len(match["partial"]) > MEASUREMENT_BLOCK:
                    # An oversized token must not silently select a previous score.
                    last = None
                    found = True
                else:
                    separator = match["separator"].strip() or " "
                    tail = metric + separator + match["partial"]
            elif not block.endswith("\n"):
                # A cut through a word must not create a new metric at column zero.
                tail = line if len(line) <= overlap else "!" + line[-overlap:]
        if block.endswith("\n"):
            found = False
            tail = ""
    if last is None or not math.isfinite(last):
        raise ValueError(f"No measurement for {metric}")
    return last


def play_step(
    folder: Path,
    step: Step,
    message: Start | Run,
    redactor: Redactor,
    resume_at: int | None = None,
) -> None:
    time.sleep(step.delay)
    read_inputs(folder)
    if step.output:
        output = step.output
        if isinstance(message, Start):
            output = redactor.text(output)
        emit(folder, output)
    if step.fail:
        raise ValueError(step.fail)
    if step.ask:
        if isinstance(message, Run):
            raise ValueError("Commands cannot ask questions")
        emit(folder, step.ask.text)
        if resume_at is not None:
            publish(folder / "home" / "step", str(resume_at))
        publish(folder / "question.json", step.ask.model_dump_json())
        emit(folder, wait_for(folder / f"{step.ask.event_id}.answer"))
    if step.silent:
        publish(folder / "silent", "")
        signal.pause()


def play_steps(
    folder: Path, scenario: Scenario, message: Start | Run, redactor: Redactor
) -> None:
    cursor = folder / "home" / "step"
    first = int(cursor.read_text()) if cursor.exists() else 0
    for index, step in enumerate(scenario.steps[first:], first):
        play_step(folder, step, message, redactor, index + 1)
    read_inputs(folder)


def play(folder: Path) -> None:
    message = TypeAdapter(Start | Run).validate_json(
        (folder / "message.json").read_bytes()
    )
    scenario = Scenario.model_validate_json((folder / "scenario.json").read_bytes())
    emit(folder, wait_for(folder / "prompt"))
    try:
        redactor = Redactor.from_session(folder)
        play_steps(folder, scenario, message, redactor)
        if isinstance(message, Run):
            result = (
                scenario.report
                if "report" in scenario.model_fields_set
                else message.report_schema.examples[0]
            )
            tags = message.context.get("prisma", {})
            metric = str(tags.get("metric", "metric"))
            simulated = (
                "report" in scenario.model_fields_set
                or "metric" not in tags
                or not scenario.steps
                or "steps" not in scenario.model_fields_set
            )
            if simulated and isinstance(result, dict) and "metric" in result:
                emit(folder, f"{metric} {result['metric']}")
            return

        result = session_report(message, scenario)
        attempt = 0
        while True:
            turn = str(uuid4())
            if attempt < len(scenario.unreported_turns):
                step = scenario.unreported_turns[attempt]
                play_step(folder, step, message, redactor)
            elif (
                message.texts is None
                or attempt
                or "report" in scenario.model_fields_set
                or scenario.bad_reports
            ):
                report = None if attempt < scenario.bad_reports else result
                publish(folder / "report.json", json.dumps(report))
            publish(folder / "turn", turn)
            feedback = folder / f"{turn}.feedback"
            while not feedback.exists():
                read_inputs(folder)
                time.sleep(0.02)
            emit(folder, feedback.read_text())
            read_inputs(folder)
            attempt += 1
    except ValidationError, OSError:
        reason = "Invalid repository configuration"
    except ValueError as exc:
        reason = str(exc)
    emit(folder, reason)
    publish(folder / "failure", reason)
    sys.exit(1)


if __name__ == "__main__":
    if sys.argv[1:] == ["--version"]:
        sys.stdout.write(version("luml-session-runner") + "\n")
    else:
        play(Path(sys.argv[1]))
