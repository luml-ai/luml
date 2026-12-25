import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.auth import AuthHandler
from luml.handlers.emails import EmailHandler
from luml.models import OrganizationMemberOrm, OrganizationOrm, UserOrm
from luml.repositories.invites import InviteRepository
from luml.repositories.users import UserRepository
from luml.schemas.user import CreateUser, CreateUserIn, User
from luml.service import AppService
from luml.settings import config
from pydantic import EmailStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


async def test_concurrent_signup_with_same_email_returns_uniform_response(
    engine: AsyncEngine,
    new_user_in: CreateUserIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = UserRepository(engine)
    get_user = repository.get_user
    checked_email = asyncio.Barrier(2)

    async def check_email(email: EmailStr) -> User | None:
        user = await get_user(email)
        await checked_email.wait()
        return user

    monkeypatch.setattr(repository, "get_user", check_email)
    monkeypatch.setattr(AuthHandler, "_AuthHandler__user_repository", repository)
    monkeypatch.setattr(
        AuthHandler, "_AuthHandler__invites_repository", InviteRepository(engine)
    )
    send_email = AsyncMock()
    monkeypatch.setattr(EmailHandler, "send_activation_email", send_email)

    async with AsyncClient(
        transport=ASGITransport(app=AppService(), raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        async with asyncio.timeout(10):
            responses = await asyncio.gather(
                *(
                    client.post(
                        "/v1/auth/signup", json=new_user_in.model_dump(mode="json")
                    )
                    for _ in range(2)
                )
            )

    assert [response.status_code for response in responses] == [200, 200]
    assert all(
        response.json() == {"detail": "Please confirm your email address"}
        for response in responses
    )
    send_email.assert_awaited_once()
    assert await get_user(new_user_in.email) is not None
    async with AsyncSession(engine) as session:
        for model in (UserOrm, OrganizationOrm, OrganizationMemberOrm):
            assert await session.scalar(select(func.count()).select_from(model)) == 1


@pytest.mark.parametrize("replaced", [False, True], ids=["same", "replaced"])
async def test_predeployment_confirmation_link_activates_only_its_account(
    engine: AsyncEngine,
    new_user: CreateUser,
    monkeypatch: pytest.MonkeyPatch,
    replaced: bool,
) -> None:
    repository = UserRepository(engine)
    user = await repository.create_user(new_user)
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(UserOrm)
            .where(UserOrm.id == user.id)
            .values(created_at=datetime.now(UTC) - timedelta(hours=1))
        )
    monkeypatch.setattr(AuthHandler, "_AuthHandler__user_repository", repository)
    monkeypatch.setattr(
        AuthHandler, "_AuthHandler__invites_repository", InviteRepository(engine)
    )
    old_token = AuthHandler(secret_key=config.AUTH_SECRET_KEY)._create_token(
        {"sub": user.email, "type": "email_confirmation"},
        expires_delta=AuthHandler.email_confirmation_token_expire - 120,
    )
    if replaced:
        await repository.delete_user(user.id)
        user = await repository.create_user(new_user)

    async with AsyncClient(
        transport=ASGITransport(app=AppService()),
        base_url="https://testserver",
        headers={"Origin": "https://testserver"},
    ) as client:
        response = await client.get(
            "/v1/auth/confirm-email", params={"confirmation_token": old_token}
        )

    assert response.status_code == (400 if replaced else 307)
    stored = await repository.get_user_by_id(user.id)
    assert stored is not None
    assert stored.email_verified is not replaced
