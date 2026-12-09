import logging
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import jwt
from pydantic import BaseModel, ValidationError

from luml.infra.agent_work import AgentWorkAccess
from luml.infra.encryption import encrypt
from luml.infra.exceptions import InsufficientPermissionsError
from luml.settings import config


class ArtifactTransfer(BaseModel):
    work_id: UUID
    agent_id: UUID
    orbit_id: UUID
    artifact_id: UUID
    method: Literal["GET", "PUT", "POST"]

    upstream: str | None = None
    part: bool = False

    @classmethod
    def issue(
        cls,
        work: AgentWorkAccess,
        artifact_id: UUID,
        method: Literal["GET", "PUT", "POST"],
        *,
        upstream: str | None = None,
        part: bool = False,
    ) -> str:
        transfer = cls(
            work_id=work.id,
            agent_id=work.agent_id,
            orbit_id=work.orbit_id,
            artifact_id=artifact_id,
            method=method,
            upstream=encrypt(upstream) if upstream is not None else None,
            part=part,
        )
        claims = transfer.model_dump(mode="json")
        claims.update(
            aud="artifact-transfer", exp=datetime.now(UTC) + timedelta(hours=12)
        )
        token = jwt.encode(claims, config.AUTH_SECRET_KEY, algorithm="HS256")
        return f"{config.API_URL}/v1/artifact-transfers/{token}"

    @classmethod
    def verify(cls, token: str, method: str) -> ArtifactTransfer:
        try:
            claims = jwt.decode(
                token,
                config.AUTH_SECRET_KEY,
                algorithms=["HS256"],
                audience="artifact-transfer",
                options={"require": ["exp"]},
            )
            transfer = cls.model_validate(claims)
        except (jwt.InvalidTokenError, ValidationError):
            raise InsufficientPermissionsError() from None
        if transfer.method != method:
            raise InsufficientPermissionsError()
        return transfer


def redact_transfer_access(record: logging.LogRecord) -> bool:
    args = record.args
    if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
        path, marker, _ = args[2].partition("/artifact-transfers/")
        if marker:
            record.args = (*args[:2], path + marker + "[redacted]", *args[3:])
    return True
