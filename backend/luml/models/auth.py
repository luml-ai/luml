from uuid import UUID

from pydantic import EmailStr
from starlette.authentication import BaseUser

from luml.infra.agent_work import AgentWorkAccess


class AuthUser(BaseUser):
    def __init__(
        self,
        user_id: UUID,
        email: EmailStr,
        full_name: str | None = None,
        disabled: bool | None = None,
    ) -> None:
        self.id = user_id
        self.email = email
        self.full_name = full_name
        self.disabled = disabled

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> EmailStr:
        return self.email


class AuthSatellite(BaseUser):
    def __init__(
        self, satellite_id: UUID, orbit_id: UUID, work: AgentWorkAccess | None = None
    ) -> None:
        self.work = work
        self.id = satellite_id
        self.orbit_id = orbit_id

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> str:
        return f"satellite-{self.id}"


class AuthRelay(BaseUser):
    def __init__(self, relay_id: UUID) -> None:
        self.id = relay_id

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> str:
        return f"relay-{self.id}"


class AuthAgent(BaseUser):
    def __init__(
        self, agent_id: UUID, key_hash: str, work_id: UUID | None = None
    ) -> None:
        self.id = agent_id
        # With the token of a piece of work, this is the key it was issued under.
        self.key_hash = key_hash
        self.work_id = work_id

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def display_name(self) -> str:
        return f"agent-{self.id}"
