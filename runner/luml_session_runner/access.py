import os
import re
from collections.abc import Iterable
from functools import cached_property
from uuid import UUID

from luml_prisma.client import WorkAccess
from pydantic import Field

from luml_runner_protocol import GitIdentity, Payload
from luml_session_runner.redaction import Redactor


def machine_login(names: Iterable[str]) -> dict[str, str]:
    name = next((name for name in names if os.environ.get(name)), None)
    return {name: os.environ[name]} if name else {}


def missing_login(title: str, names: Iterable[str]) -> str:
    return (
        f"No {title} login on the client's machine. "
        f"Start the client with one of: {', '.join(names)}"
    )


def refuse_login_secrets(
    secrets: Iterable[str], title: str, names: Iterable[str]
) -> None:
    match sorted(set(secrets) & set(names)):
        case []:
            return
        case [name]:
            reason = f"The agent secret {name} has the name of the {title} login."
            action = "Remove it"
        case clashing:
            listed = ", ".join(clashing)
            reason = f"The agent secrets {listed} have the names of {title} logins."
            action = "Remove them"
    raise ValueError(f"{reason} {action} from the agent's secrets.")


class Access(Payload):
    secrets: dict[str, str] = Field(repr=False)
    # The harness's own login, from the client's environment rather than the platform.
    login: dict[str, str] = Field(default_factory=dict, repr=False)
    work: WorkAccess | None = None

    @property
    def values(self) -> dict[str, str]:
        values = self.secrets | self.login
        if self.work:
            values["LUML_API_KEY"] = self.work.token
        return values

    @cached_property
    def redactor(self) -> Redactor:
        return Redactor(self.values)

    def environment(
        self, collection_id: UUID | None, identity: GitIdentity | None = None
    ) -> dict[str, str]:
        env: dict[str, str] = {}
        if identity:
            for role in ("AUTHOR", "COMMITTER"):
                env[f"GIT_{role}_NAME"] = identity.name
                env[f"GIT_{role}_EMAIL"] = identity.email
        if self.work:
            env.update(
                LUML_API_KEY=self.work.token,
                # Sessions can sit on a network where the client's address fails.
                LUML_BASE_URL=os.environ.get("LUML_RUNNER_SESSION_PLATFORM_URL")
                or self.work.platform_url,
                LUML_ORGANIZATION_ID=str(self.work.organization_id),
                LUML_ORBIT_ID=str(self.work.orbit_id),
            )
            if collection_id:
                env["LUML_COLLECTION_ID"] = str(collection_id)
        for name, value in self.secrets.items():
            if name in env or name in {"LUML_PRISMA_PAIRING_KEY", "LUML_COLLECTION_ID"}:
                raise ValueError(reserved_secret(name))
            if (
                not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or not value
                or "\x00" in value
            ):
                raise ValueError("Invalid agent secret")
            env[name] = value
        return env


def reserved_secret(name: str) -> str:
    if name.startswith("GIT_"):
        reason = (
            f"The agent secret {name} has the name of the git identity the "
            "platform sets."
        )
    else:
        reason = f"The agent secret {name} has a name reserved for the client."
    return f"{reason} Remove it from the agent's secrets."
