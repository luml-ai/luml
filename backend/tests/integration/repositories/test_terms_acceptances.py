from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest
from luml.models import TermsAcceptanceOrm
from luml.repositories.users import UserRepository
from luml.schemas.terms import TermsAcceptanceMethod
from luml.schemas.user import CreateUser
from sqlalchemy import select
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
