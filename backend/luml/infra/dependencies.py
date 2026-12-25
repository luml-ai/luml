from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import HTTPException, Request, status

from luml.infra.agent_work import current_agent_work
from luml.infra.db import engine
from luml.infra.exceptions import InsufficientPermissionsError
from luml.models.auth import AuthAgent
from luml.repositories.agent_work import AgentWorkRepository

agent_work = AgentWorkRepository(engine)


async def orbit_work_context(request: Request) -> AsyncIterator[None]:
    if not isinstance(request.user, AuthAgent) or "orbit_id" not in request.path_params:
        yield
        return
    # For now an agent's key alone does not use its orbit rights.
    if request.user.work_id is None:
        raise InsufficientPermissionsError()
    try:
        orbit_id = UUID(str(request.path_params["orbit_id"]))
        org_id = UUID(str(request.path_params["organization_id"]))
    except (KeyError, ValueError):
        raise InsufficientPermissionsError() from None
    access = await agent_work.access(
        request.user.work_id, request.user.id, orbit_id, key_hash=request.user.key_hash
    )
    if access.organization_id != org_id:
        raise InsufficientPermissionsError()
    with current_agent_work.set(access):
        yield


class UserAuthentication:
    def __init__(self, scopes: list[str]) -> None:
        self.scopes = scopes

    def __call__(self, request: Request) -> None:
        if not request.user.is_authenticated:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
            )

        if (
            isinstance(request.user, AuthAgent)
            and (work := current_agent_work.get()) is not None
            and work.agent_id == request.user.id
            and {"api_key", "jwt"}.intersection(self.scopes)
        ):
            return

        if not any(scope in request.auth.scopes for scope in self.scopes):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This endpoint requires "
                f"{', '.join(self.scopes)} authentication.",
            )
