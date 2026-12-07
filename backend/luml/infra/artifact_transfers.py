from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import jwt
from pydantic import BaseModel, ValidationError

from luml.infra.agent_work import AgentWorkAccess
from luml.infra.exceptions import InsufficientPermissionsError
from luml.settings import config


class ArtifactTransfer(BaseModel):
    work_id: UUID
    agent_id: UUID
    orbit_id: UUID
    artifact_id: UUID
    method: Literal["GET", "PUT", "POST"]

    @classmethod
    def issue(
        cls,
        work: AgentWorkAccess,
        artifact_id: UUID,
        method: Literal["GET", "PUT", "POST"],
    ) -> str:
        transfer = cls(
            work_id=work.id,
            agent_id=work.agent_id,
            orbit_id=work.orbit_id,
            artifact_id=artifact_id,
            method=method,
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
