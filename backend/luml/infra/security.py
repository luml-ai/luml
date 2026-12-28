import hmac
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from uuid import UUID

from starlette.authentication import AuthCredentials, AuthenticationBackend
from starlette.requests import HTTPConnection

from luml.handlers.agents import WORK_TOKEN_PREFIX, AgentHandler
from luml.handlers.api_keys import APIKeyHandler
from luml.handlers.auth import AuthHandler
from luml.handlers.relays import RELAY_TOKEN_PREFIX, RelayHandler
from luml.handlers.satellites import SatelliteHandler
from luml.infra.db import engine
from luml.infra.exceptions import AuthError, InsufficientPermissionsError
from luml.models import AuthRelay, AuthSatellite, AuthUser
from luml.models.auth import AuthAgent
from luml.repositories.agent_work import AgentWorkRepository
from luml.schemas.permissions import Action, Resource
from luml.settings import config

type AuthPrincipal = AuthUser | AuthSatellite | AuthRelay | AuthAgent


class UnknownKeys:
    size = 10_000
    seconds = 60.0

    def __init__(self) -> None:
        self._expiries: OrderedDict[bytes, float] = OrderedDict()

    async def lookup[T](
        self, key: str, find: Callable[[str], Awaitable[T | None]]
    ) -> T | None:
        digest = hmac.digest(config.AUTH_SECRET_KEY.encode(), key.encode(), "sha256")
        if self._expiries.get(digest, 0.0) > time.monotonic():
            return None
        found = await find(key)
        if found is None:
            self._expiries[digest] = time.monotonic() + self.seconds
            self._expiries.move_to_end(digest)
            if len(self._expiries) > self.size:
                self._expiries.popitem(last=False)
        return found


class JWTAuthenticationBackend(AuthenticationBackend):
    def __init__(self) -> None:
        self.auth_handler = AuthHandler(
            secret_key=config.AUTH_SECRET_KEY,
        )
        self.api_key_handler = APIKeyHandler()
        self.satellite_handler = SatelliteHandler()
        self.relay_handler = RelayHandler()
        self.agent_handler = AgentHandler()
        self.agent_work = AgentWorkRepository(engine)
        self.unknown_keys = UnknownKeys()

    async def _authenticate_with_api_key(
        self, token: str
    ) -> tuple[AuthCredentials, AuthPrincipal] | None:
        user = await self.unknown_keys.lookup(
            token, self.api_key_handler.authenticate_api_key
        )
        if user and not user.disabled:
            auth_user = AuthUser(
                user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                disabled=user.disabled,
            )
            return AuthCredentials(["authenticated", "api_key"]), auth_user
        return None

    async def _authenticate_with_satellite_key(
        self, token: str
    ) -> tuple[AuthCredentials, AuthPrincipal] | None:
        sat = await self.unknown_keys.lookup(
            token, self.satellite_handler.authenticate_api_key
        )
        if sat is None:
            return None
        work = None
        if "." in token:
            _, work_id, agent_id = token.split(".")
            try:
                work = await self.agent_work.access(
                    UUID(work_id), UUID(agent_id), sat.orbit_id
                )
            except InsufficientPermissionsError:
                return None
            if not work.permits(Resource.SATELLITE, Action.CREATE):
                return None
        await self.satellite_handler.touch_last_seen(sat)
        return AuthCredentials(["authenticated", "satellite"]), AuthSatellite(
            sat.id, sat.orbit_id, work
        )

    async def _authenticate_with_relay_token(
        self, token: str
    ) -> tuple[AuthCredentials, AuthPrincipal] | None:
        relay = await self.unknown_keys.lookup(
            token, self.relay_handler.authenticate_token
        )
        if relay:
            return AuthCredentials(["authenticated", "relay"]), AuthRelay(relay.id)
        return None

    async def _authenticate_with_jwt_token(
        self, token: str
    ) -> tuple[AuthCredentials, AuthPrincipal] | None:
        try:
            user_id, fingerprint = self.auth_handler._verify_token(token)
            if await self.auth_handler.is_token_blacklisted(token):
                return None
            user = await self.auth_handler.handle_get_current_user(user_id, fingerprint)
            auth_user = AuthUser(
                user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                disabled=user.disabled,
            )
            return AuthCredentials(["authenticated", "jwt"]), auth_user
        except AuthError:
            return None

    async def authenticate(
        self,
        conn: HTTPConnection,
    ) -> tuple[AuthCredentials, AuthPrincipal] | None:
        authorization: str | None = conn.headers.get("Authorization")
        token: str | None = None

        if authorization:
            try:
                scheme, token_value = authorization.split()
                if scheme.lower() != "bearer":
                    return None
                token = token_value
            except ValueError:
                return None
        else:
            token = conn.cookies.get("access_token")

        if token:
            if token.startswith("pair_"):
                agent = await self.unknown_keys.lookup(
                    token, self.agent_handler.authenticate
                )
                return (
                    (AuthCredentials(["authenticated", "agent"]), agent)
                    if agent
                    else None
                )
            if token.startswith(WORK_TOKEN_PREFIX):
                agent = await self.unknown_keys.lookup(
                    token, self.agent_handler.authenticate_work_token
                )
                return (
                    (AuthCredentials(["authenticated", "agent_work"]), agent)
                    if agent
                    else None
                )
            if token.startswith("dfs_"):
                return await self._authenticate_with_api_key(token)
            if token.startswith("dfssat_"):
                return await self._authenticate_with_satellite_key(token)
            if token.startswith(RELAY_TOKEN_PREFIX):
                return await self._authenticate_with_relay_token(token)
            return await self._authenticate_with_jwt_token(token)

        return None
