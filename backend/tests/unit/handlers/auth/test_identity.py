import pytest
from luml.handlers.auth import AuthHandler
from luml.infra.exceptions import AuthError
from luml.schemas.user import ChangeEmailIn, ChangePasswordIn, UpdateUserIn, User

from tests.support.mocks import CollaboratorMocks
from tests.unit.handlers.auth.conftest import Passwords


async def test_profile_update_writes_by_id(
    mocks: CollaboratorMocks[AuthHandler], user: User
) -> None:
    mocks.user_repository.update_user_by_id.return_value = True

    assert await mocks.handler.update_user(user.id, UpdateUserIn(full_name="Changed"))

    mocks.user_repository.update_user_by_id.assert_awaited_once_with(
        user.id, {"full_name": "Changed"}
    )
    mocks.user_repository.get_user.assert_not_awaited()


async def test_profile_update_without_changes_writes_nothing(
    mocks: CollaboratorMocks[AuthHandler], user: User
) -> None:
    assert not await mocks.handler.update_user(user.id, UpdateUserIn())

    mocks.user_repository.update_user_by_id.assert_not_awaited()


async def test_profile_update_of_a_missing_account_is_not_found(
    mocks: CollaboratorMocks[AuthHandler], user: User
) -> None:
    mocks.user_repository.update_user_by_id.return_value = False

    with pytest.raises(AuthError, match="User not found") as error:
        await mocks.handler.update_user(user.id, UpdateUserIn(full_name="Changed"))

    assert error.value.status_code == 404


async def test_password_change_reads_and_writes_by_id(
    mocks: CollaboratorMocks[AuthHandler], user: User, passwords: Passwords
) -> None:
    mocks.user_repository.get_user_by_id.return_value = user
    mocks.user_repository.update_password.return_value = True

    tokens = await mocks.handler.handle_change_password(
        user.id,
        ChangePasswordIn(
            current_password=passwords.password, new_password="new-password"
        ),
    )

    mocks.user_repository.get_user_by_id.assert_awaited_once_with(user.id)
    new_hash = mocks.user_repository.update_password.await_args.args[1]
    mocks.user_repository.update_password.assert_awaited_once_with(user.id, new_hash)
    assert mocks.handler._verify_token(tokens.access_token) == (
        user.id,
        mocks.handler._credentials_fingerprint(
            user.model_copy(update={"hashed_password": new_hash})
        ),
    )
    mocks.user_repository.get_user.assert_not_awaited()


async def test_email_change_request_reads_the_account_by_id(
    mocks: CollaboratorMocks[AuthHandler], user: User, passwords: Passwords
) -> None:
    mocks.user_repository.get_user_by_id.return_value = user
    mocks.user_repository.email_exists.return_value = True

    await mocks.handler.handle_change_email(
        user.id,
        ChangeEmailIn(new_email="new@example.com", current_password=passwords.password),
    )

    mocks.user_repository.get_user_by_id.assert_awaited_once_with(user.id)
    mocks.user_repository.get_user.assert_not_awaited()


@pytest.mark.parametrize("operation", ["password", "email"])
async def test_account_operations_on_a_missing_account_are_not_found(
    mocks: CollaboratorMocks[AuthHandler],
    user: User,
    passwords: Passwords,
    operation: str,
) -> None:
    mocks.user_repository.get_user_by_id.return_value = None

    call = (
        mocks.handler.handle_change_password(
            user.id,
            ChangePasswordIn(
                current_password=passwords.password, new_password="new-password"
            ),
        )
        if operation == "password"
        else mocks.handler.handle_change_email(
            user.id,
            ChangeEmailIn(
                new_email="new@example.com", current_password=passwords.password
            ),
        )
    )

    with pytest.raises(AuthError, match="User not found") as error:
        await call

    assert error.value.status_code == 404
    mocks.user_repository.update_password.assert_not_awaited()
    mocks.emails_handler.send_email_change_confirmation.assert_not_awaited()


async def test_account_deletion_deletes_by_id(
    mocks: CollaboratorMocks[AuthHandler], user: User
) -> None:
    await mocks.handler.handle_delete_account(user.id)

    mocks.user_repository.delete_user.assert_awaited_once_with(user.id)
