import logging
from datetime import UTC, datetime
from uuid import UUID

from luml.infra.db import engine
from luml.infra.exceptions import NotFoundError
from luml.infra.rate_limits import Count, limit_requests
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.live_session_tokens import LiveSessionTokenRepository
from luml.repositories.live_sessions import LiveSessionRepository
from luml.repositories.relays import RelayRepository
from luml.schemas.live_session import (
    LIVE_SESSION_GRANT_LIFETIME,
    LiveSession,
    LiveSessionStatus,
    LiveSessionToken,
    SessionTokenKind,
)
from luml.schemas.permissions import Action, Resource
from luml.schemas.relay import (
    RelayDescription,
    RelayReportIn,
    SessionTokenValidateIn,
    SessionTokenVerdict,
    ViewerGrantVerdict,
)
from luml.settings import Settings, config

logger = logging.getLogger(__name__)


def _inactive_reason(
    token: LiveSessionToken, live_session: LiveSession, relay_id: UUID
) -> str | None:
    if token.expires_at <= datetime.now(UTC):
        return "expired"
    if live_session.relay_id != relay_id:
        return "its session is not on this relay"
    if live_session.status == LiveSessionStatus.ENDED:
        return "its session has ended"
    return None


def _log_inactive(relay_id: UUID, credential: str, reason: str) -> None:
    logger.info("Relay %s: %s is inactive, %s", relay_id, credential, reason)


class RelayWorkerHandler:
    """What a relay asks LUML; every answer is scoped to the calling relay.

    An inactive verdict never says why, so a public relay cannot be used to
    probe which sessions exist; the reason goes to the log only.
    """

    _work = AgentWorkRepository(engine)
    __relay_repo = RelayRepository(engine)
    __session_repo = LiveSessionRepository(engine)
    __token_repo = LiveSessionTokenRepository(engine)

    def __init__(self, settings: Settings = config) -> None:
        self._app_origins = [
            origin.strip() for origin in settings.CORS_ORIGINS.split(",")
        ]
        self._app_url = settings.APP_URL

    async def describe(self, relay_id: UUID) -> RelayDescription:
        relay = await self.__relay_repo.get_relay(relay_id)
        if relay is None:
            raise NotFoundError("Relay not found")
        return RelayDescription(
            id=relay.id,
            label=relay.label,
            base_domain=relay.base_domain,
            agent_url=relay.agent_url,
            status=relay.status,
            app_origins=self._app_origins,
            app_url=self._app_url,
        )

    async def _work_permitted(
        self, token: LiveSessionToken, session: LiveSession
    ) -> bool:
        if token.user_id != session.user_id:
            return False
        if token.work_id is None:
            return token.user_id is not None and (
                session.agent_id is None or token.kind == SessionTokenKind.VIEW
            )
        return session.agent_id is not None and await self._work.credential_permitted(
            token.work_id,
            session.agent_id,
            session.orbit_id,
            Resource.LIVE_SESSION,
            Action.READ if token.kind == SessionTokenKind.VIEW else Action.CREATE,
        )

    async def validate_token(
        self, relay_id: UUID, data: SessionTokenValidateIn
    ) -> SessionTokenVerdict:
        found = await self.__token_repo.get_token_with_session(data.token)
        if found is None:
            _log_inactive(relay_id, "token", "unknown")
            return SessionTokenVerdict(active=False)
        token, live_session = found
        reason = _inactive_reason(token, live_session, relay_id)
        if token.work_id and not data.supports_work_sessions:
            reason = "relay cannot revalidate work"
        elif not await self._work_permitted(token, live_session):
            reason = "work is no longer authorized"
        elif token.launched_at is not None:
            # From its launch on, the row is a grant reachable only by its id.
            reason = "already launched"
        elif data.launch and token.kind != SessionTokenKind.VIEW:
            reason = "only view tokens launch"
        if reason is not None:
            _log_inactive(relay_id, "token", reason)
            return SessionTokenVerdict(active=False)

        await limit_requests(Count.per_relay("relay_requests_per_relay", relay_id))
        if data.launch:
            launched = await self.__token_repo.launch_view_token(
                token.id, datetime.now(UTC) + LIVE_SESSION_GRANT_LIFETIME
            )
            if launched is None:
                _log_inactive(relay_id, "token", "launched concurrently")
                return SessionTokenVerdict(active=False)
            token = launched
        if token.kind == SessionTokenKind.VIEW:
            await self.__session_repo.record_viewer_activity(token.session_id)
        return SessionTokenVerdict(
            active=True,
            kind=token.kind,
            session_id=token.session_id,
            user_id=live_session.agent_id if token.work_id else token.user_id,
            work_scoped=token.work_id is not None,
            expires_at=token.expires_at,
            grant_id=token.id if data.launch else None,
            destination=token.destination if data.launch else None,
        )

    async def check_grant(
        self, relay_id: UUID, grant_id: UUID, *, supports_work_sessions: bool = False
    ) -> ViewerGrantVerdict:
        found = await self.__token_repo.get_grant_with_session(grant_id)
        if found is None:
            _log_inactive(relay_id, "grant", "unknown")
            return ViewerGrantVerdict(active=False)
        grant, live_session = found
        reason = _inactive_reason(grant, live_session, relay_id)
        if grant.work_id and not supports_work_sessions:
            reason = "relay cannot revalidate work"
        elif not await self._work_permitted(grant, live_session):
            reason = "work is no longer authorized"
        elif grant.launched_at is None:
            reason = "not launched"
        if reason is not None:
            _log_inactive(relay_id, "grant", reason)
            return ViewerGrantVerdict(active=False)

        await limit_requests(Count.per_relay("relay_requests_per_relay", relay_id))
        await self.__session_repo.record_viewer_activity(grant.session_id)
        return ViewerGrantVerdict(
            active=True,
            session_id=grant.session_id,
            user_id=live_session.agent_id if grant.work_id else grant.user_id,
            work_scoped=grant.work_id is not None,
            expires_at=grant.expires_at,
        )

    async def report(self, relay_id: UUID, report: RelayReportIn) -> None:
        await self.__relay_repo.record_report(
            relay_id, report.connected_agents, report.capabilities
        )
