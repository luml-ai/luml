import json
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

type MessageContent = dict[str, JsonValue]
type ConfirmationStatus = Literal["done", "failed", "not supported"]
type MessageText = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]


class AgentMessage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    key: MessageText | None
    content: MessageContent

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: MessageContent) -> MessageContent:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        if len(encoded) > 65536:
            raise ValueError("Message content exceeds 64 KiB")
        return value


class MessageConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ConfirmationStatus
    reason: Annotated[MessageText, StringConstraints(max_length=2048)] | None = None

    @model_validator(mode="after")
    def check_failure_reason(self) -> Self:
        if self.status == "failed" and not (self.reason and self.reason.strip()):
            raise ValueError("A failed message requires a reason")
        return self


class MessageOutcome(AgentMessage):
    agent_id: UUID
    status: ConfirmationStatus | Literal["not delivered"]
    reason: str | None
