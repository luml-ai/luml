from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

type Text = Annotated[str, StringConstraints(pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")]
type Tags = dict[Text, JsonValue]
COMMAND_STOP_HEADER = "X-Command-Stopping"
IMAGE_REPORTER_HEADER = "X-Image-Reporter"
LOG_SIZE_HEADER = "X-Final-Log-Size"
STARTUP_STEER_HEADER = "X-Startup-Steer"
SESSION_LOST = "Session is not running"
INTERRUPTED = "An earlier session was interrupted. Continue in its workspace."
SESSION_IMAGE = "luml-session:0.1.0"
CLIENT_IMAGE = "luml-client:0.1.0"


type ImageReference = Annotated[
    str,
    StringConstraints(
        max_length=512,
        pattern=(
            r"^(?:[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*(?::[0-9]{1,5})?/)?"
            r"(?:[a-z0-9]+(?:[._-]+[a-z0-9]+)*/)*[a-z0-9]+(?:[._-]+[a-z0-9]+)*"
            r"(?::[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127})?(?:@sha256:[0-9a-f]{64})?$"
        ),
    ),
]


# One token that cannot be read as a command-line option. OpenCode uses provider/model.
type ModelName = Annotated[
    str,
    StringConstraints(
        max_length=200, pattern=r"^[^\s\x00-\x1f\x7f-\x9f-][^\s\x00-\x1f\x7f-\x9f]*$"
    ),
]
type Effort = Annotated[str, StringConstraints(pattern=r"^[a-z]{1,32}$")]
type HarnessVersion = Annotated[
    str, StringConstraints(max_length=64, pattern=r"^[0-9A-Za-z][0-9A-Za-z.+-]*$")
]
type VariableName = Annotated[
    str, StringConstraints(max_length=64, pattern=r"^[A-Z_][A-Z0-9_]*$")
]
# Git drops these characters from an identity, so a name with them would change.
type GitName = Annotated[
    str,
    StringConstraints(
        max_length=100,
        pattern=r"^[^\x00-\x1f\x7f<>]*[^\s\x00-\x1f\x7f<>][^\x00-\x1f\x7f<>]*$",
    ),
]
type GitEmail = Annotated[
    str,
    StringConstraints(
        max_length=254, pattern=r"^[^\s\x00-\x1f\x7f<>@]+@[^\s\x00-\x1f\x7f<>@]+$"
    ),
]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# The platform is updated before its clients: what it sends may have new fields.
FROM_PLATFORM = ConfigDict(extra="ignore")


class SessionImage(Payload):
    image: ImageReference


class ImageReport(SessionImage):
    harness_version: HarnessVersion | None = None
    tested_version: HarnessVersion | None = None
    # Names only: the login itself stays on the client's machine.
    harness_login: VariableName | None = None
    login_names: list[VariableName] = Field(default_factory=list, max_length=16)
    # Increases with each report of one client process, so a late one is ignored.
    sequence: int = Field(0, ge=0, lt=2**63)


class ImageUpdate(SessionImage):
    model_config = FROM_PLATFORM
    paired_at: datetime


class ClientImageReport(SessionImage):
    # A Docker image ID or a registry digest.
    image_id: (
        Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")] | None
    ) = None
    sequence: int = Field(0, ge=0, lt=2**63)


class HarnessChange(Payload):
    model_config = FROM_PLATFORM
    harness: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,31}$")]
    paired_at: datetime


class Workspace(Payload):
    model_config = FROM_PLATFORM
    key: Text
    repository: Text | None = None
    branch: Text | None = None
    parent: Text | None = None

    @model_validator(mode="after")
    def check_origin(self) -> Self:
        if self.parent is None:
            if not self.repository or not self.branch:
                raise ValueError("A repository and branch are required")
        elif self.repository or self.branch or self.parent == self.key:
            raise ValueError("Expected another workspace as the only source")
        return self


class Message(Payload):
    model_config = FROM_PLATFORM
    context: dict[Text, Tags] = Field(default_factory=dict)


class GitIdentity(Payload):
    model_config = FROM_PLATFORM
    name: GitName
    email: GitEmail


class ReportForm(BaseModel):
    """JSON Schema with a sample response for scripted clients."""

    model_config = ConfigDict(extra="allow")
    examples: list[JsonValue] = Field(min_length=1)


class SessionTexts(Payload):
    # Texts from a newer platform are ignored; only an unknown place fails a start.
    model_config = ConfigDict(extra="ignore")
    instructions: Text
    missing_report: Text
    refused_report: Text
    steer: Text
    continuation: Text
    skills: Text | None = None


class Start(Message):
    action: Literal["start"] = "start"
    prompt: Text
    texts: SessionTexts | None = None
    report_schema: ReportForm
    harness: Text
    model: ModelName | None = None
    effort: Effort | None = None
    git_identity: GitIdentity | None = None
    workspaces: list[Workspace] = Field(min_length=1)
    skill_ids: list[UUID] = Field(default_factory=list)
    work_id: UUID
    record_experiment: bool = False
    collection_id: UUID | None = None

    @model_validator(mode="after")
    def unique_keys(self) -> Self:
        if len({ws.key for ws in self.workspaces}) != len(self.workspaces):
            raise ValueError("Duplicate workspace")
        return self


class Run(Message):
    action: Literal["run"] = "run"
    command: Text
    workspace: Workspace
    report_schema: ReportForm
    git_identity: GitIdentity | None = None


class Steer(Message):
    action: Literal["steer"] = "steer"
    session_id: UUID
    text: Text


class Resume(Message):
    action: Literal["resume"] = "resume"
    session_id: UUID
    input: Text


class Control(Message):
    action: Literal["interrupt", "stop"]
    session_id: UUID


class Probe(Message):
    action: Literal["probe"] = "probe"
    session_id: UUID


class Attach(Message):
    action: Literal["attach"] = "attach"
    session_id: UUID
    connection_id: UUID


class LogUpload(Payload):
    model_config = FROM_PLATFORM
    offset: int = Field(ge=0)
    number: int = Field(ge=0)
    url: Text
    index_url: Text | None
    azure: bool
    max_bytes: int | None = Field(
        default=None, gt=0, exclude_if=lambda value: value is None
    )


class Release(Message):
    action: Literal["release"] = "release"
    keys: list[Text] = Field(min_length=1)


type SessionMessage = Annotated[
    Start | Steer | Resume | Control | Probe | Attach | Release,
    Field(discriminator="action"),
]
sessions = TypeAdapter(SessionMessage)


class Event(Payload):
    event_id: UUID = Field(default_factory=uuid4)


class ReportRefused(Payload):
    model_config = FROM_PLATFORM
    refusal: Text


class Started(Event):
    kind: Literal["started"] = "started"
    branches: dict[Text, Text]


class Heartbeat(Event):
    kind: Literal["heartbeat"] = "heartbeat"


class Receipt(Event):
    kind: Literal["read", "interrupted", "resumed"]
    message_id: UUID


class Asked(Event):
    kind: Literal["question", "choice"]
    text: Text
    options: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_options(self) -> Self:
        if self.kind == "choice":
            if len(set(self.options)) < 2 or len(set(self.options)) != len(
                self.options
            ):
                raise ValueError("A choice needs distinct options")
        elif self.options:
            raise ValueError("A question takes free text")
        return self


class Ended(Event):
    kind: Literal["ended"] = "ended"
    status: Literal["succeeded", "failed", "stopped"]
    report: JsonValue = None
    reason: Text | None = None
    log_key: Text | None = None

    @classmethod
    def failed_command(
        cls, reason: str, *, event_id: UUID | None = None, measured: JsonValue = None
    ) -> Self:
        """A runner failure is not evidence that the measurement code needs repair."""
        report: dict[str, JsonValue] = {"failure": "runner"}
        if isinstance(measured, dict) and "metric" in measured:
            report["metric"] = measured["metric"]
        return cls(
            status="failed", event_id=event_id or uuid4(), reason=reason, report=report
        )

    @property
    def runner_failure(self) -> bool:
        if self.status != "failed":
            return False
        if self.report is None:
            # Older runners reported a lost command with only this reason.
            return self.reason == "Session process was lost"
        return isinstance(self.report, dict) and self.report.get("failure") == "runner"

    @model_validator(mode="after")
    def failure_reason(self) -> Self:
        if self.status == "failed" and self.reason is None:
            raise ValueError("A failure needs a reason")
        return self


type Report = Annotated[
    Started | Heartbeat | Receipt | Asked | Ended, Field(discriminator="kind")
]
