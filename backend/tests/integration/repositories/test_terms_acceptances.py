import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest
from luml.models import TermsAcceptanceOrm, UserOrm
from luml.repositories.users import UserRepository
from luml.schemas.terms import TermsAcceptanceMethod
from luml.schemas.user import AuthProvider, CreateUser, UpdateUser
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

VERSION = "2026-12-06"
NEXT_VERSION = "2027-03-01"


@pytest.fixture
def repository(engine: AsyncEngine) -> UserRepository:
    return UserRepository(engine)


async def _acceptances(engine: AsyncEngine) -> list[TermsAcceptanceOrm]:
    async with AsyncSession(engine) as session:
        return list(
            await session.scalars(
                select(TermsAcceptanceOrm).order_by(TermsAcceptanceOrm.version)
            )
        )


async def _wait_for_lock_waiter(session: AsyncSession) -> None:
    async with asyncio.timeout(10):
        while not await session.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() "
                "AND pid <> pg_backend_pid() AND wait_event_type = 'Lock'"
            )
        ):
            await session.execute(text("SELECT pg_stat_clear_snapshot()"))
            await asyncio.sleep(0.02)


class TestTermsAcceptances:
    async def test_signup_with_accepted_terms_stores_the_acceptance(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)

        (acceptance,) = await _acceptances(engine)
        assert (acceptance.user_id, acceptance.version, acceptance.method) == (
            user.id,
            VERSION,
            TermsAcceptanceMethod.SIGNUP,
        )
        assert datetime.now(UTC) - acceptance.accepted_at < timedelta(minutes=1)
        assert await repository.has_accepted_terms(user.id, VERSION)

    async def test_signup_without_accepted_terms_stores_nothing(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user)

        assert await _acceptances(engine) == []
        assert not await repository.has_accepted_terms(user.id, VERSION)

    async def test_accepting_a_version_twice_keeps_the_first_acceptance(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)

        await repository.accept_terms(user.id, VERSION, TermsAcceptanceMethod.PROMPT)

        (acceptance,) = await _acceptances(engine)
        assert acceptance.method == TermsAcceptanceMethod.SIGNUP

    async def test_accepting_a_newer_version_keeps_the_earlier_acceptance(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)

        await repository.accept_terms(
            user.id, NEXT_VERSION, TermsAcceptanceMethod.PROMPT
        )

        assert [
            (acceptance.version, acceptance.method)
            for acceptance in await _acceptances(engine)
        ] == [
            (VERSION, TermsAcceptanceMethod.SIGNUP),
            (NEXT_VERSION, TermsAcceptanceMethod.PROMPT),
        ]
        assert await repository.has_accepted_terms(user.id, NEXT_VERSION)

    async def test_acceptance_of_one_account_does_not_count_for_another(
        self, repository: UserRepository, new_user: CreateUser
    ) -> None:
        await repository.create_user(new_user, accepted_terms_version=VERSION)
        other = await repository.create_user(
            new_user.model_copy(update={"email": "other@example.com"})
        )

        assert not await repository.has_accepted_terms(other.id, VERSION)

    async def test_deleting_the_account_keeps_its_acceptances_and_dates_the_deletion(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)
        await repository.accept_terms(
            user.id, NEXT_VERSION, TermsAcceptanceMethod.PROMPT
        )
        other = await repository.create_user(
            new_user.model_copy(update={"email": "other@example.com"}),
            accepted_terms_version=VERSION,
        )

        await repository.delete_user(user.id)

        assert await repository.get_user_by_id(user.id) is None
        kept = {
            (acceptance.user_id, acceptance.version): acceptance
            for acceptance in await _acceptances(engine)
        }
        assert kept.keys() == {
            (user.id, VERSION),
            (user.id, NEXT_VERSION),
            (other.id, VERSION),
        }
        for version in (VERSION, NEXT_VERSION):
            deleted_at = kept[user.id, version].account_deleted_at
            assert deleted_at is not None
            assert datetime.now(UTC) - deleted_at < timedelta(minutes=1)
        assert kept[other.id, VERSION].account_deleted_at is None

    async def test_signup_that_is_rolled_back_leaves_no_acceptance(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)

        await repository.delete_signup(user.id)

        assert await _acceptances(engine) == []

    async def test_accepting_for_an_account_that_is_gone_stores_nothing(
        self, repository: UserRepository, engine: AsyncEngine
    ) -> None:
        await repository.accept_terms(uuid7(), VERSION, TermsAcceptanceMethod.PROMPT)

        assert await _acceptances(engine) == []

    @pytest.mark.parametrize("write", ["signup", "prompt", "deletion"])
    async def test_acceptances_are_purged_90_days_after_the_account_was_deleted(
        self,
        repository: UserRepository,
        engine: AsyncEngine,
        new_user: CreateUser,
        write: str,
    ) -> None:
        now = datetime.now(UTC)
        expired, retained = uuid7(), uuid7()
        async with AsyncSession(engine) as session, session.begin():
            session.add_all(
                [
                    TermsAcceptanceOrm(
                        user_id=expired,
                        version=VERSION,
                        method=TermsAcceptanceMethod.SIGNUP,
                        account_deleted_at=now - timedelta(days=90, minutes=1),
                    ),
                    TermsAcceptanceOrm(
                        user_id=retained,
                        version=VERSION,
                        method=TermsAcceptanceMethod.SIGNUP,
                        account_deleted_at=now - timedelta(days=89, hours=23),
                    ),
                ]
            )

        if write == "signup":
            await repository.create_user(new_user, accepted_terms_version=VERSION)
        else:
            user = await repository.create_user(new_user)
            assert len(await _acceptances(engine)) == 2
            if write == "prompt":
                await repository.accept_terms(
                    user.id, VERSION, TermsAcceptanceMethod.PROMPT
                )
            else:
                await repository.delete_user(user.id)

        remaining = {acceptance.user_id for acceptance in await _acceptances(engine)}
        assert expired not in remaining
        assert retained in remaining

    async def test_live_accounts_keep_their_acceptances_past_90_days(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user)
        async with AsyncSession(engine) as session, session.begin():
            session.add(
                TermsAcceptanceOrm(
                    user_id=user.id,
                    version=VERSION,
                    method=TermsAcceptanceMethod.SIGNUP,
                    accepted_at=datetime.now(UTC) - timedelta(days=400),
                )
            )

        await repository.accept_terms(
            user.id, NEXT_VERSION, TermsAcceptanceMethod.PROMPT
        )

        assert [acceptance.version for acceptance in await _acceptances(engine)] == [
            VERSION,
            NEXT_VERSION,
        ]

    async def test_provider_takeover_of_an_unconfirmed_signup_discards_its_acceptances(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)
        other = await repository.create_user(
            new_user.model_copy(update={"email": "other@example.com"}),
            accepted_terms_version=VERSION,
        )

        assert await repository.update_user(
            UpdateUser(email=user.email, auth_method=AuthProvider.GOOGLE),
            discard_unconfirmed_signup_acceptances=True,
        )

        assert [acceptance.user_id for acceptance in await _acceptances(engine)] == [
            other.id
        ]
        assert not await repository.has_accepted_terms(user.id, VERSION)
        converted = await repository.get_user_by_id(user.id)
        assert converted is not None
        assert converted.auth_method == AuthProvider.GOOGLE

    async def test_provider_signin_without_a_takeover_keeps_the_acceptances(
        self, repository: UserRepository, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)

        assert await repository.update_user(
            UpdateUser(email=user.email, auth_method=AuthProvider.GOOGLE)
        )

        assert await repository.has_accepted_terms(user.id, VERSION)

    async def test_takeover_that_cannot_be_saved_keeps_the_acceptances(
        self, repository: UserRepository, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)

        with pytest.raises(IntegrityError):
            await repository.update_user(
                UpdateUser(email=user.email, auth_method=None),
                discard_unconfirmed_signup_acceptances=True,
            )

        assert await repository.has_accepted_terms(user.id, VERSION)
        unchanged = await repository.get_user_by_id(user.id)
        assert unchanged is not None
        assert unchanged.auth_method == AuthProvider.EMAIL

    async def test_repeated_signup_of_an_unconfirmed_account_stores_the_acceptance(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user)

        await repository.accept_terms(user.id, VERSION, TermsAcceptanceMethod.SIGNUP)

        (acceptance,) = await _acceptances(engine)
        assert (acceptance.user_id, acceptance.method) == (
            user.id,
            TermsAcceptanceMethod.SIGNUP,
        )

    @pytest.mark.parametrize(
        "changes", [{"auth_method": AuthProvider.GOOGLE}, {"email_verified": True}]
    )
    async def test_signup_acceptance_is_stored_only_for_an_unconfirmed_email_account(
        self,
        repository: UserRepository,
        engine: AsyncEngine,
        new_user: CreateUser,
        changes: dict[str, object],
    ) -> None:
        user = await repository.create_user(new_user)
        await repository.update_user_by_id(user.id, changes)

        await repository.accept_terms(user.id, VERSION, TermsAcceptanceMethod.SIGNUP)

        assert await _acceptances(engine) == []

        await repository.accept_terms(user.id, VERSION, TermsAcceptanceMethod.PROMPT)

        (acceptance,) = await _acceptances(engine)
        assert acceptance.method == TermsAcceptanceMethod.PROMPT

    async def test_takeover_discards_a_signup_acceptance_that_is_being_stored(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user)
        async with AsyncSession(engine) as session, session.begin():
            await session.scalar(
                select(UserOrm.id)
                .where(UserOrm.id == user.id)
                .with_for_update(key_share=True)
            )
            session.add(
                TermsAcceptanceOrm(
                    user_id=user.id,
                    version=VERSION,
                    method=TermsAcceptanceMethod.SIGNUP,
                )
            )
            await session.flush()
            takeover = asyncio.create_task(
                repository.update_user(
                    UpdateUser(email=user.email, auth_method=AuthProvider.GOOGLE),
                    discard_unconfirmed_signup_acceptances=True,
                )
            )
            try:
                await _wait_for_lock_waiter(session)
            except BaseException:
                takeover.cancel()
                raise

        assert await takeover
        assert await _acceptances(engine) == []

    async def test_signup_acceptance_that_waits_for_a_takeover_is_not_stored(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user)
        async with AsyncSession(engine) as session, session.begin():
            await session.scalar(
                select(UserOrm.id).where(UserOrm.id == user.id).with_for_update()
            )
            await session.execute(
                update(UserOrm)
                .where(UserOrm.id == user.id)
                .values(auth_method=AuthProvider.GOOGLE)
            )
            acceptance = asyncio.create_task(
                repository.accept_terms(user.id, VERSION, TermsAcceptanceMethod.SIGNUP)
            )
            try:
                await _wait_for_lock_waiter(session)
            except BaseException:
                acceptance.cancel()
                raise

        await acceptance
        assert await _acceptances(engine) == []

    @pytest.mark.parametrize(
        "changes", [{"email_verified": True}, {"auth_method": AuthProvider.GOOGLE}]
    )
    async def test_takeover_keeps_the_acceptances_of_an_account_that_changed_meanwhile(
        self,
        repository: UserRepository,
        engine: AsyncEngine,
        new_user: CreateUser,
        changes: dict[str, object],
    ) -> None:
        user = await repository.create_user(new_user, accepted_terms_version=VERSION)
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                update(UserOrm).where(UserOrm.id == user.id).values(**changes)
            )
            takeover = asyncio.create_task(
                repository.update_user(
                    UpdateUser(email=user.email, auth_method=AuthProvider.MICROSOFT),
                    discard_unconfirmed_signup_acceptances=True,
                )
            )
            try:
                await _wait_for_lock_waiter(session)
            except BaseException:
                takeover.cancel()
                raise

        assert await takeover
        assert await repository.has_accepted_terms(user.id, VERSION)
        converted = await repository.get_user_by_id(user.id)
        assert converted is not None
        assert converted.auth_method == AuthProvider.MICROSOFT

    async def test_deletion_dates_an_acceptance_that_is_being_stored(
        self, repository: UserRepository, engine: AsyncEngine, new_user: CreateUser
    ) -> None:
        user = await repository.create_user(new_user)
        async with AsyncSession(engine) as session, session.begin():
            await session.scalar(
                select(UserOrm.id)
                .where(UserOrm.id == user.id)
                .with_for_update(key_share=True)
            )
            session.add(
                TermsAcceptanceOrm(
                    user_id=user.id,
                    version=VERSION,
                    method=TermsAcceptanceMethod.PROMPT,
                )
            )
            await session.flush()
            deletion = asyncio.create_task(repository.delete_user(user.id))
            try:
                await _wait_for_lock_waiter(session)
            except BaseException:
                deletion.cancel()
                raise

        await deletion
        assert await repository.get_user_by_id(user.id) is None
        (acceptance,) = await _acceptances(engine)
        assert acceptance.account_deleted_at is not None

    async def test_purge_of_expired_acceptances_can_use_the_deletion_date_index(
        self, engine: AsyncEngine
    ) -> None:
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(text("SET LOCAL enable_seqscan = off"))
            plan = list(
                await session.scalars(
                    text(
                        "EXPLAIN DELETE FROM terms_acceptances "
                        "WHERE account_deleted_at < now() - interval '90 days'"
                    )
                )
            )

        assert any("ix_terms_acceptances_account_deleted_at" in line for line in plan)
