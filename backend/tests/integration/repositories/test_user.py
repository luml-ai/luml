import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from luml.models import (
    AgentOrm,
    OrbitOrm,
    OrganizationMemberOrm,
    OrganizationOrm,
    RelayOrm,
    TrackOrm,
    UserOrm,
)
from luml.repositories.artifacts import ArtifactRepository
from luml.repositories.tracks import TrackEntryRepository, TrackRepository
from luml.repositories.users import UserRepository
from luml.schemas.artifacts import ArtifactCreate, ArtifactStatus
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.schemas.tracks import TrackCreate, TrackEntryCreate
from luml.schemas.user import (
    AuthProvider,
    CreateUser,
    CurrentUserOut,
    UpdateUser,
    User,
)
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.builders import set_signed_up_at
from tests.support.seeds import CollectionFixtureData, OrganizationFixtureData

TRACK_ENTRY_AUTHOR = "Track Author"


@dataclass
class UserFixtureData:
    engine: AsyncEngine
    repo: UserRepository
    user: User


@pytest.fixture
async def seeded_user(engine: AsyncEngine, new_user: CreateUser) -> UserFixtureData:
    repo = UserRepository(engine)

    user = await repo.create_user(new_user)

    return UserFixtureData(engine=engine, repo=repo, user=user)


@pytest.fixture
def repository(engine: AsyncEngine) -> UserRepository:
    return UserRepository(engine)


class TestUserRepository:
    async def test_create_user_creates_personal_organization_with_member(
        self, repository: UserRepository
    ) -> None:
        user_create = CreateUser(
            email=f"test_{uuid.uuid4()}@example.com",
            full_name="Test User",
            disabled=False,
            email_verified=True,
            auth_method=AuthProvider.EMAIL,
            photo=None,
            hashed_password="hashed_password",
        )

        created_user = await repository.create_user(user_create)
        fetched_user = await repository.get_user(user_create.email)
        assert fetched_user
        fetched_org = (await repository.get_user_organizations(fetched_user.id))[0]
        assert fetched_org
        fetched_org_member = (await repository.get_organization_users(fetched_org.id))[
            0
        ]

        assert fetched_org.name == "Test's organization"
        assert fetched_org_member
        assert fetched_org_member.organization_id == fetched_org.id
        assert created_user == fetched_user

    async def test_delete_signup_removes_user_and_organization(
        self, repository: UserRepository, engine: AsyncEngine
    ) -> None:
        signup, other = (
            CreateUser(
                email=f"test_{uuid.uuid4()}@example.com",
                full_name=full_name,
                disabled=False,
                email_verified=False,
                auth_method=AuthProvider.EMAIL,
                photo=None,
                hashed_password="hashed_password",
            )
            for full_name in ("Signup User", "Other User")
        )
        signup_user = await repository.create_user(signup)
        other_user = await repository.create_user(other)
        signup_org = (await repository.get_user_organizations(signup_user.id))[0]
        other_org = (await repository.get_user_organizations(other_user.id))[0]

        await repository.delete_signup(signup_user.id)

        assert await repository.get_user(signup.email) is None
        assert await repository.get_organization_users(signup_org.id) == []
        async with AsyncSession(engine) as session:
            remaining = set(
                await session.scalars(
                    select(OrganizationOrm.id).where(
                        OrganizationOrm.id.in_([signup_org.id, other_org.id])
                    )
                )
            )
        assert remaining == {other_org.id}
        assert await repository.get_user(other.email) is not None

    async def test_delete_signup_keeps_an_activated_account(
        self, repository: UserRepository
    ) -> None:
        signup = CreateUser(
            email=f"test_{uuid.uuid4()}@example.com",
            full_name="Signup User",
            disabled=False,
            email_verified=False,
            auth_method=AuthProvider.EMAIL,
            photo=None,
            hashed_password="hashed_password",
        )
        user = await repository.create_user(signup)
        organization = (await repository.get_user_organizations(user.id))[0]
        await repository.update_user(
            UpdateUser(email=signup.email, email_verified=True)
        )

        await repository.delete_signup(user.id)

        kept = await repository.get_user(signup.email)
        assert kept is not None
        assert kept.email_verified
        assert [org.id for org in await repository.get_user_organizations(user.id)] == [
            organization.id
        ]

    async def test_delete_expired_signups_removes_user_organization_and_membership(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        long_ago = datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime
        for _ in range(2):
            expired = await repository.create_user(
                new_user.model_copy(
                    update={"email": f"expired_{uuid.uuid4().hex}@example.com"}
                )
            )
            await set_signed_up_at(engine, expired.id, long_ago)
        recent = await repository.create_user(new_user)
        recent_organization = (await repository.get_user_organizations(recent.id))[0]

        await repository.delete_expired_signups()

        async with AsyncSession(engine) as session:
            assert list(await session.scalars(select(UserOrm.id))) == [recent.id]
            assert list(await session.scalars(select(OrganizationOrm.id))) == [
                recent_organization.id
            ]
            assert list(
                await session.scalars(select(OrganizationMemberOrm.user_id))
            ) == [recent.id]

    @pytest.mark.parametrize(
        ("age", "deleted"),
        [
            (UserRepository.unconfirmed_signup_lifetime - timedelta.resolution, False),
            (UserRepository.unconfirmed_signup_lifetime, True),
        ],
        ids=["last-moment", "expiry-moment"],
    )
    async def test_delete_expired_signups_starts_once_the_lifetime_has_passed(
        self,
        repository: UserRepository,
        engine: AsyncEngine,
        new_user: CreateUser,
        monkeypatch: pytest.MonkeyPatch,
        age: timedelta,
        deleted: bool,
    ) -> None:
        signed_up_at = datetime(2026, 1, 1, 12, tzinfo=UTC)
        user = await repository.create_user(new_user)
        await set_signed_up_at(engine, user.id, signed_up_at)
        clock = Mock()
        clock.now.return_value = signed_up_at + age
        monkeypatch.setattr("luml.repositories.users.datetime", clock)

        await repository.delete_expired_signups()

        assert (await repository.get_user_by_id(user.id) is None) is deleted

    @pytest.mark.parametrize(
        "kept_because",
        [
            "confirmed",
            "google",
            "microsoft",
            "disabled",
            "api_key",
            "other_member",
            "orbit",
            "agent",
            "skill",
            "relay",
        ],
    )
    async def test_delete_expired_signups_keeps_accounts_that_are_not_plain_signups(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
        new_user: CreateUser,
        kept_because: str,
    ) -> None:
        engine = seeded_organization.engine
        long_ago = datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime * 2
        user = await repository.create_user(
            new_user.model_copy(update={"email": "signup@example.com"})
        )
        organization = (await repository.get_user_organizations(user.id))[0]
        plain_signup = await repository.create_user(
            new_user.model_copy(update={"email": "plain-signup@example.com"})
        )
        for signed_up in (user, plain_signup):
            await set_signed_up_at(engine, signed_up.id, long_ago)
        user_changes = {
            "confirmed": {"email_verified": True},
            "google": {"auth_method": AuthProvider.GOOGLE.value},
            "microsoft": {"auth_method": AuthProvider.MICROSOFT.value},
            "disabled": {"disabled": True},
            "api_key": {"hashed_api_key": "api-key-hash"},
        }
        async with AsyncSession(engine) as session, session.begin():
            if kept_because in user_changes:
                await session.execute(
                    update(UserOrm)
                    .where(UserOrm.id == user.id)
                    .values(**user_changes[kept_because])
                )
            elif kept_because == "other_member":
                session.add(
                    OrganizationMemberOrm(
                        user_id=seeded_organization.user.id,
                        organization_id=organization.id,
                        role=OrgRole.MEMBER,
                    )
                )
            elif kept_because == "orbit":
                session.add(
                    OrbitOrm(
                        name="orbit",
                        organization_id=organization.id,
                        bucket_secret_id=seeded_organization.bucket_secret.id,
                    )
                )
            elif kept_because == "agent":
                session.add(AgentOrm(organization_id=organization.id))
            elif kept_because == "skill":
                session.add(
                    TrackOrm(
                        organization_id=organization.id,
                        name="skill",
                        artifact_type="skill",
                    )
                )
            else:
                session.add(
                    RelayOrm(
                        organization_id=organization.id,
                        label="relay",
                        base_domain="relay.example.com",
                        agent_url="wss://relay.example.com",
                        token_hash="relay-token-hash",
                    )
                )

        await repository.delete_expired_signups()

        assert await repository.get_user_by_id(plain_signup.id) is None
        assert await repository.get_user_by_id(user.id) is not None
        assert [org.id for org in await repository.get_user_organizations(user.id)] == [
            organization.id
        ]

    async def test_delete_expired_signups_keeps_an_account_with_a_bucket_secret(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        data = seeded_organization
        await set_signed_up_at(
            data.engine,
            data.user.id,
            datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime * 2,
        )
        async with AsyncSession(data.engine) as session:
            organizations_before = await session.scalar(
                select(func.count()).select_from(OrganizationOrm)
            )

        await repository.delete_expired_signups()

        assert await repository.get_user_by_id(data.user.id) is not None
        async with AsyncSession(data.engine) as session:
            assert (
                await session.scalar(select(func.count()).select_from(OrganizationOrm))
                == organizations_before
            )

    async def test_delete_expired_signups_deletes_a_bounded_batch_per_run(
        self,
        repository: UserRepository,
        engine: AsyncEngine,
        new_user: CreateUser,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(UserRepository, "expired_signups_batch", 2)
        long_ago = datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime
        for _ in range(3):
            expired = await repository.create_user(
                new_user.model_copy(
                    update={"email": f"expired_{uuid.uuid4().hex}@example.com"}
                )
            )
            await set_signed_up_at(engine, expired.id, long_ago)

        remaining = []
        for _ in range(2):
            await repository.delete_expired_signups()
            async with AsyncSession(engine) as session:
                remaining.append(
                    (
                        await session.scalar(select(func.count()).select_from(UserOrm)),
                        await session.scalar(
                            select(func.count()).select_from(OrganizationOrm)
                        ),
                    )
                )

        assert remaining == [(1, 1), (0, 0)]

    async def test_delete_expired_signups_does_not_wait_for_a_locked_signup(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        long_ago = datetime.now(UTC) - UserRepository.unconfirmed_signup_lifetime
        locked, free = [
            await repository.create_user(
                new_user.model_copy(
                    update={"email": f"expired_{uuid.uuid4().hex}@example.com"}
                )
            )
            for _ in range(2)
        ]
        for signup in (locked, free):
            await set_signed_up_at(engine, signup.id, long_ago)

        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                select(UserOrm.id).where(UserOrm.id == locked.id).with_for_update()
            )
            async with asyncio.timeout(5):
                await repository.delete_expired_signups()

        assert await repository.get_user_by_id(locked.id) is not None
        assert await repository.get_user_by_id(free.id) is None

    async def test_get_user_returns_user(
        self, repository: UserRepository, seeded_user: UserFixtureData
    ) -> None:
        fetched_user = await repository.get_user(seeded_user.user.email)

        assert fetched_user
        assert isinstance(fetched_user, User)

    async def test_get_current_user_returns_user_without_password_hash(
        self, repository: UserRepository, seeded_user: UserFixtureData
    ) -> None:
        fetched_user = await repository.get_current_user_by_id(seeded_user.user.id)

        assert fetched_user
        assert isinstance(fetched_user, CurrentUserOut)
        assert fetched_user.auth_method == seeded_user.user.auth_method
        assert fetched_user.id
        assert fetched_user.email
        assert hasattr(fetched_user, "full_name")
        assert hasattr(fetched_user, "disabled")
        assert hasattr(fetched_user, "photo")
        assert "hashed_password" not in fetched_user.model_dump()
        assert "hashed_password" not in fetched_user.model_dump_json()

    async def test_delete_user_removes_user(
        self, repository: UserRepository, seeded_user: UserFixtureData
    ) -> None:
        await repository.delete_user(seeded_user.user.id)
        fetch_deleted_user = await repository.get_user(seeded_user.user.email)

        assert fetch_deleted_user is None

    async def test_delete_user_keeps_track_entry_added_by_user(
        self,
        repository: UserRepository,
        engine: AsyncEngine,
        seeded_collection: CollectionFixtureData,
        new_artifact: ArtifactCreate,
        new_user: CreateUser,
    ) -> None:
        entry_repository = TrackEntryRepository(engine)
        author = await repository.create_user(
            new_user.model_copy(update={"email": f"author_{uuid.uuid4()}@example.com"})
        )
        await repository.create_organization_member(
            OrganizationMemberCreate(
                user_id=author.id,
                organization_id=seeded_collection.organization.id,
                role=OrgRole.MEMBER,
            )
        )

        artifact = await ArtifactRepository(engine).create_artifact(
            new_artifact.model_copy(
                update={
                    "collection_id": seeded_collection.collection.id,
                    "status": ArtifactStatus.UPLOADED,
                }
            )
        )
        track = await TrackRepository(engine).create_track(
            TrackCreate(
                orbit_id=seeded_collection.orbit.id,
                name="account-deletion-track",
                artifact_type=artifact.type,
            )
        )
        entry = await entry_repository.create_entry(
            TrackEntryCreate(
                track_id=track.id,
                artifact_id=artifact.id,
                added_by=TRACK_ENTRY_AUTHOR,
            )
        )

        await repository.delete_user(author.id)

        assert await repository.get_user(author.email) is None
        persisted_entry = await entry_repository.get_entry(entry.id)
        assert persisted_entry is not None
        assert persisted_entry.added_by == TRACK_ENTRY_AUTHOR

    async def test_update_user_marks_email_verified(
        self, repository: UserRepository, seeded_user: UserFixtureData
    ) -> None:
        user_update_data = UpdateUser(email=seeded_user.user.email, email_verified=True)

        await repository.update_user(user_update_data)
        fetched_user = await repository.get_user(user_update_data.email)

        assert fetched_user
        assert fetched_user.email == user_update_data.email
        assert fetched_user.email_verified == user_update_data.email_verified

    async def test_update_user_returns_false_when_user_not_found(
        self, repository: UserRepository, seeded_user: UserFixtureData
    ) -> None:
        user_update_data = {"email": "test@example.com", "email_verified": True}

        updated_user = await repository.update_user(
            UpdateUser.model_validate(user_update_data)
        )

        assert updated_user is False


@pytest.mark.parametrize("operation", ["profile", "password", "delete"])
async def test_account_mutations_target_the_account_by_id(
    repository: UserRepository,
    engine: AsyncEngine,
    new_user: CreateUser,
    operation: str,
) -> None:
    original = await repository.create_user(new_user)
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(UserOrm)
            .where(UserOrm.id == original.id)
            .values(email="changed@example.com")
        )
    replacement = await repository.create_user(new_user)
    organizations = await repository.get_user_organizations(replacement.id)

    if operation == "profile":
        assert await repository.update_user_by_id(original.id, {"full_name": "Changed"})
    elif operation == "password":
        assert await repository.update_password(original.id, "new-hash")
    else:
        await repository.delete_user(original.id)

    assert await repository.get_user(new_user.email) == replacement
    assert await repository.get_user_organizations(replacement.id) == organizations
    changed = await repository.get_user_by_id(original.id)
    if operation == "delete":
        assert changed is None
    else:
        assert changed is not None
        assert changed.email == "changed@example.com"
        assert (changed.full_name, changed.hashed_password) == (
            ("Changed", original.hashed_password)
            if operation == "profile"
            else (original.full_name, "new-hash")
        )


@pytest.mark.parametrize("operation", ["profile", "password"])
async def test_account_mutations_of_a_missing_id_report_nothing_changed(
    repository: UserRepository, operation: str
) -> None:
    missing = uuid.uuid4()

    if operation == "profile":
        assert not await repository.update_user_by_id(missing, {"full_name": "x"})
    else:
        assert not await repository.update_password(missing, "new-hash")


async def test_get_user_created_before_ignores_a_newer_account(
    repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
) -> None:
    user = await repository.create_user(new_user)
    async with AsyncSession(engine) as session:
        created_at = await session.scalar(
            select(UserOrm.created_at).where(UserOrm.id == user.id)
        )
    assert created_at is not None

    assert await repository.get_user_created_before(user.email, created_at) == user
    assert (
        await repository.get_user_created_before(
            user.email, created_at - timedelta(seconds=1)
        )
        is None
    )
