from typing import Annotated
from uuid import UUID

import jwt
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from jwt.exceptions import InvalidTokenError
from starlette.responses import JSONResponse, RedirectResponse

from luml.clients.oauth_providers import (
    OAuthGoogleProvider,
    OAuthMicrosoftProvider,
)
from luml.handlers.auth import AuthHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.exceptions import AuthError, RefreshTokenReusedError
from luml.infra.rate_limits import (
    Count,
    limit_attempts,
    limit_auth_attempts,
    limit_requests,
    sender_count,
)
from luml.schemas.auth import ForgotPasswordIn, Token
from luml.schemas.user import (
    ChangeEmailIn,
    ChangePasswordIn,
    CreateUserIn,
    CurrentUserOut,
    DetailResponse,
    SignInAPIResponse,
    SignInUser,
    UpdateUserIn,
)
from luml.settings import config

is_user_authenticated = UserAuthentication(["jwt"])

auth_router = APIRouter(prefix="/auth", tags=["auth"])

api_key_validate_router = APIRouter(
    prefix="/auth/api-keys",
    tags=["api-keys"],
    dependencies=[Depends(UserAuthentication(["api_key"]))],
)


@api_key_validate_router.get("/validate", status_code=status.HTTP_204_NO_CONTENT)
async def validate_api_key() -> None:
    return


auth_handler = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
google_auth_handler = AuthHandler(
    secret_key=config.AUTH_SECRET_KEY, oauth_provider=OAuthGoogleProvider
)
microsoft_auth_handler = AuthHandler(
    secret_key=config.AUTH_SECRET_KEY, oauth_provider=OAuthMicrosoftProvider
)


def set_auth_cookies(response: Response, data: Token) -> None:
    response.set_cookie(
        key="access_token",
        value=data.access_token,
        httponly=True,
        secure=True,
        samesite=config.AUTH_COOKIE_SAMESITE,
        path="/",
        max_age=auth_handler.access_token_expire,
    )

    if data.refresh_token:
        response.set_cookie(
            key="refresh_token",
            value=data.refresh_token,
            httponly=True,
            secure=True,
            samesite=config.AUTH_COOKIE_SAMESITE,
            path="/",
            max_age=auth_handler.refresh_token_expire,
        )


def delete_auth_cookies(response: Response) -> None:
    for key in ("access_token", "refresh_token"):
        response.delete_cookie(
            key=key,
            httponly=True,
            secure=True,
            samesite=config.AUTH_COOKIE_SAMESITE,
            path="/",
        )


def token_subject(token: str, token_type: str) -> str | None:
    try:
        payload = jwt.decode(token, config.AUTH_SECRET_KEY, algorithms=["HS256"])
    except InvalidTokenError:
        return None
    subject = payload.get("sub")
    if payload.get("type") != token_type or not isinstance(subject, str):
        return None
    return subject


async def limit_token_requests(request: Request, token: str, token_type: str) -> None:
    try:
        user_id = UUID(token_subject(token, token_type) or "")
    except ValueError:
        return
    count = Count.per_user("browser_session_requests_per_user", user_id)
    if sender_count(request) != count:
        await limit_requests(count)


@auth_router.post("/signup", response_model=DetailResponse)
async def signup(request: Request, create_user: CreateUserIn) -> dict[str, str]:
    async with limit_auth_attempts(
        Count.per_ip("signup_per_ip", request),
        Count.per_email("signup_per_email", create_user.email),
    ):
        return await auth_handler.handle_signup(create_user)


@auth_router.post("/signin", response_model=SignInAPIResponse)
async def signin(
    request: Request, user: SignInUser, response: Response
) -> SignInAPIResponse:
    async with limit_auth_attempts(
        Count.per_ip("signin_failures_per_ip", request, failures_only=True),
        Count.per_email("signin_per_email", user.email),
        Count.per_email("password_failures_per_email", user.email, failures_only=True),
    ):
        signin_response = await auth_handler.handle_signin(user)
    set_auth_cookies(response, signin_response.token)
    return SignInAPIResponse(
        detail="Successfully signed in", user_id=signin_response.user_id
    )


@auth_router.get("/google/login")
async def google_login() -> RedirectResponse:
    state = google_auth_handler.create_oauth_state()
    response = RedirectResponse(google_auth_handler.get_oauth_login_url(state))
    response.set_cookie(
        key="__Host-oauth_google_state",
        value=state,
        httponly=True,
        secure=True,
        samesite=config.AUTH_COOKIE_SAMESITE,
        path="/",
        max_age=300,
    )
    return response


@auth_router.get("/google/callback", response_model=SignInAPIResponse)
async def google_callback(
    request: Request,
    response: Response,
    state: Annotated[str | None, Query(max_length=4096)] = None,
    code: Annotated[str | None, Query(max_length=4096)] = None,
) -> SignInAPIResponse:
    async with limit_attempts(
        Count.per_ip("google_signin_failures_per_ip", request, failures_only=True)
    ):
        google_auth_handler.validate_oauth_state(
            state, request.cookies.get("__Host-oauth_google_state")
        )
        signin_response = await google_auth_handler.handle_oauth(code)
    response.delete_cookie(
        "__Host-oauth_google_state",
        httponly=True,
        secure=True,
        samesite=config.AUTH_COOKIE_SAMESITE,
        path="/",
    )
    set_auth_cookies(response, signin_response.token)
    return SignInAPIResponse(
        detail="Successfully authenticated with Google", user_id=signin_response.user_id
    )


@auth_router.post("/refresh", response_model=DetailResponse)
async def refresh(
    request: Request, response: Response
) -> dict[str, str] | JSONResponse:
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Refresh token not found")
    await limit_token_requests(request, refresh_token, "refresh")

    try:
        tokens = await auth_handler.handle_refresh_token(refresh_token)
    except RefreshTokenReusedError:
        raise
    except AuthError as error:
        failure = JSONResponse(
            status_code=error.status_code, content={"detail": error.message}
        )
        delete_auth_cookies(failure)
        return failure
    set_auth_cookies(response, tokens)
    return {"detail": "Tokens refreshed successfully"}


@auth_router.post("/forgot-password", response_model=DetailResponse)
async def forgot_password(request: Request, data: ForgotPasswordIn) -> dict[str, str]:
    async with limit_auth_attempts(
        Count.per_ip("password_reset_request_per_ip", request),
        Count.per_email("password_reset_request_per_email", data.email),
    ):
        await auth_handler.send_password_reset_email(data.email)
    return {"detail": "Password reset email has been sent"}


@auth_router.get("/users/me", response_model=CurrentUserOut)
async def get_current_user_info(request: Request) -> CurrentUserOut:
    if not request.user.is_authenticated and request.cookies.get("refresh_token"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Session refresh required"
        )
    is_user_authenticated(request)
    return await auth_handler.handle_get_current_user(request.user.id)


@auth_router.delete("/users/me", response_model=DetailResponse)
async def delete_account(
    request: Request,
    _: Annotated[None, Depends(is_user_authenticated)],
) -> dict[str, str]:
    await auth_handler.handle_delete_account(request.user.id)
    return {"detail": "Account deleted successfully"}


@auth_router.post("/change-password", response_model=DetailResponse)
async def change_password(
    request: Request,
    response: Response,
    passwords: ChangePasswordIn,
    _: Annotated[None, Depends(is_user_authenticated)],
) -> dict[str, str]:
    await limit_requests(Count.per_user("password_change_per_user", request.user.id))
    tokens = await auth_handler.handle_change_password(request.user.id, passwords)
    set_auth_cookies(response, tokens)
    return {"detail": "Password changed successfully"}


@auth_router.post("/change-email", response_model=DetailResponse)
async def change_email(
    request: Request,
    data: ChangeEmailIn,
    _: Annotated[None, Depends(is_user_authenticated)],
) -> dict[str, str]:
    async with limit_auth_attempts(
        Count.per_user("email_change_request_per_user", request.user.id)
    ):
        return await auth_handler.handle_change_email(request.user.id, data)


@auth_router.get("/change-email/confirm")
async def confirm_email_change(
    request: Request,
    token: Annotated[str, Query(min_length=1, max_length=4096)],
    background_tasks: BackgroundTasks,
) -> RedirectResponse:
    async with limit_auth_attempts(
        Count.per_ip("email_change_confirmation_per_ip", request)
    ):
        try:
            change = await auth_handler.handle_confirm_email_change(token)
        except AuthError as error:
            outcome = (
                "in-use" if error.status_code == status.HTTP_409_CONFLICT else "invalid"
            )
            return RedirectResponse(f"{config.APP_URL}/email-changed?status={outcome}")
    if change is not None:
        background_tasks.add_task(auth_handler.send_email_changed_notice, change)
    response = RedirectResponse(f"{config.APP_URL}/email-changed?status=changed")
    delete_auth_cookies(response)
    return response


@auth_router.patch("/users/me", response_model=DetailResponse)
async def update_user_profile(
    request: Request,
    update_user: UpdateUserIn,
    _: Annotated[None, Depends(is_user_authenticated)],
) -> dict[str, str]:
    return {
        "detail": "User profile updated successfully"
        if (await auth_handler.update_user(request.user.id, update_user))
        else "No changes made to the user profile"
    }


@auth_router.post("/logout", response_model=DetailResponse)
async def logout(request: Request, response: Response) -> dict[str, str]:
    access_token = request.cookies.get("access_token")
    refresh_token = request.cookies.get("refresh_token")

    if not refresh_token:
        raise HTTPException(status_code=401, detail="Refresh token not found")
    await limit_token_requests(request, refresh_token, "refresh")

    await auth_handler.handle_logout(access_token, refresh_token)

    delete_auth_cookies(response)

    return {"detail": "Successfully logged out"}


@auth_router.get("/confirm-email")
async def confirm_email(
    request: Request,
    confirmation_token: str,
) -> RedirectResponse:
    await limit_token_requests(request, confirmation_token, "email_confirmation")
    await auth_handler.handle_email_confirmation(confirmation_token)
    return RedirectResponse(f"{config.APP_URL}/email-confirmed")


@auth_router.post("/reset-password", response_model=DetailResponse)
async def reset_password(
    request: Request,
    reset_token: Annotated[str, Body()],
    new_password: Annotated[str, Body(min_length=8, max_length=128)],
) -> dict[str, str]:
    counts = [Count.per_ip("password_reset_per_ip", request)]
    if (subject := token_subject(reset_token, "password_reset")) is not None:
        counts.append(Count.per_email("password_reset_per_email", subject))
    async with limit_auth_attempts(*counts):
        await auth_handler.handle_reset_password(reset_token, new_password)
    return {"detail": "Password reset successfully"}


@auth_router.get("/microsoft/login")
async def microsoft_login() -> RedirectResponse:
    state = microsoft_auth_handler.create_oauth_state()
    response = RedirectResponse(microsoft_auth_handler.get_oauth_login_url(state))
    response.set_cookie(
        key="__Host-oauth_microsoft_state",
        value=state,
        httponly=True,
        secure=True,
        samesite=config.AUTH_COOKIE_SAMESITE,
        path="/",
        max_age=300,
    )
    return response


@auth_router.get("/microsoft/callback")
async def microsoft_callback(
    request: Request,
    response: Response,
    state: Annotated[str | None, Query(max_length=4096)] = None,
    code: Annotated[str | None, Query(max_length=4096)] = None,
) -> SignInAPIResponse:
    async with limit_attempts(
        Count.per_ip("microsoft_signin_failures_per_ip", request, failures_only=True)
    ):
        microsoft_auth_handler.validate_oauth_state(
            state, request.cookies.get("__Host-oauth_microsoft_state")
        )
        signin_response = await microsoft_auth_handler.handle_oauth(code)
    response.delete_cookie(
        "__Host-oauth_microsoft_state",
        httponly=True,
        secure=True,
        samesite=config.AUTH_COOKIE_SAMESITE,
        path="/",
    )
    set_auth_cookies(response, signin_response.token)

    return SignInAPIResponse(
        detail="Successfully authenticated with Microsoft",
        user_id=signin_response.user_id,
    )
