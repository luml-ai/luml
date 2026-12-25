import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime
from time import time
from typing import Any
from uuid import UUID, uuid4

import httpx2
import jwt
from argon2 import (
    PasswordHasher,
    exceptions as argon2_exceptions,
)
from jwt.exceptions import InvalidTokenError
from pydantic import EmailStr
from sqlalchemy.exc import IntegrityError

from luml.clients.oauth_providers import (
    OAuthProvider,
)
from luml.handlers.emails import EmailHandler
from luml.infra.db import engine
from luml.infra.exceptions import (
    ApplicationError,
    AuthError,
    EmailDeliveryError,
    NotFoundError,
    RefreshTokenReusedError,
)
from luml.infra.observability import traced
from luml.repositories.base import violates
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.schemas.auth import OAuthLogin, OAuthSignupPending, Token
from luml.schemas.terms import TermsAcceptanceMethod, TermsOut
from luml.schemas.user import (
    AuthProvider,
    ChangeEmailIn,
    ChangePasswordIn,
    CreateUser,
    CreateUserIn,
    CurrentUserOut,
    EmailChange,
    SignInResponse,
    SignInUser,
    UpdateUser,
    UpdateUserIn,
    User,
)
from luml.settings import config

logger = logging.getLogger(__name__)


class AuthHandler:
    __user_repository = UserRepository(engine)
    __token_black_list_repository = TokenBlackListRepository(engine)
    __emails_handler = EmailHandler()
    _password_hasher: PasswordHasher = PasswordHasher()
    email_confirmation_token_expire = 86400
    password_reset_token_expire = 3600
    email_change_token_expire = 86400
    oauth_signup_token_expire = 900
    legacy_token_clock_skew = 60

    def __init__(
        self,
        secret_key: str,
        oauth_provider: type[OAuthProvider] | None = None,
        algorithm: str = "HS256",
        access_token_expire: int = 10800,  # 3 hours
        refresh_token_expire: int = 604800,  # 7 days
    ) -> None:
        self.secret_key = secret_key
        self.algorithm = algorithm
        self.oauth_provider = oauth_provider
        self.access_token_expire = access_token_expire
        self.refresh_token_expire = refresh_token_expire

    @classmethod
    def _verify_password(cls, plain_password: str, hashed_password: str) -> bool:
        with traced("password verify"):
            try:
                cls._password_hasher.verify(hashed_password, plain_password)
                return True
            except (
                argon2_exceptions.VerificationError,
                argon2_exceptions.InvalidHash,
            ):
                return False

    @classmethod
    def _get_password_hash(cls, password: str) -> str:
        with traced("password hash"):
            return cls._password_hasher.hash(password)

    @staticmethod
    def _get_email_confirmation_link(token: str) -> str:
        return f"{config.API_URL}/v1/auth/confirm-email?confirmation_token={token}"

    @staticmethod
    def _get_email_change_link(token: str) -> str:
        return f"{config.API_URL}/v1/auth/change-email/confirm?token={token}"

    @staticmethod
    def _get_password_reset_link(token: str) -> str:
        return f"{config.APP_URL}/change-password?token={token}"

    def _generate_email_confirmation_token(self, user: User) -> str:
        return self._create_token(
            data={"sub": str(user.id), "type": "email_confirmation"},
            expires_delta=self.email_confirmation_token_expire,
        )

    def _generate_password_reset_token(self, user: User) -> str:
        return self._create_token(
            data={
                "sub": str(user.id),
                "type": "password_reset",
                "fp": self._credentials_fingerprint(user),
                "jti": str(uuid4()),
            },
            expires_delta=self.password_reset_token_expire,
        )

    def _create_token(self, data: dict[str, Any], expires_delta: int) -> str:
        to_encode = data.copy()
        expire = int(time()) + expires_delta
        to_encode.update({"exp": expire})
        return jwt.encode(to_encode, self.secret_key, algorithm=self.algorithm)

    def _credentials_fingerprint(self, user: User | CurrentUserOut) -> str:
        material = f"{user.hashed_password or ''}\n{user.email}"
        return hmac.new(
            self.secret_key.encode(), material.encode(), hashlib.sha256
        ).hexdigest()[:32]

    def _legacy_password_fingerprint(self, hashed_password: str | None) -> str:
        return hmac.new(
            self.secret_key.encode(), (hashed_password or "").encode(), hashlib.sha256
        ).hexdigest()[:32]

    def _create_tokens(self, user: User | CurrentUserOut) -> Token:
        fingerprint = self._credentials_fingerprint(user)
        access_token = self._create_token(
            data={
                "sub": str(user.id),
                "type": "access",
                "fp": fingerprint,
                "jti": str(uuid4()),
            },
            expires_delta=self.access_token_expire,
        )
        refresh_token = self._create_token(
            data={
                "sub": str(user.id),
                "type": "refresh",
                "fp": fingerprint,
                "jti": str(uuid4()),
            },
            expires_delta=self.refresh_token_expire,
        )
        return Token(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
        )

    def _verify_token(self, token: str) -> tuple[UUID, str]:
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
        except InvalidTokenError as err:
            raise AuthError("Invalid token", 401) from err
        if payload.get("type") != "access":
            raise AuthError("Invalid token type", 401)
        fingerprint = payload.get("fp")
        if not isinstance(fingerprint, str):
            raise AuthError("Invalid token", 401)
        try:
            return UUID(str(payload.get("sub"))), fingerprint
        except ValueError as err:
            raise AuthError("Invalid token", 401) from err

    async def _token_user(
        self, payload: dict[str, Any], lifetime: int, *, fingerprinted: bool = True
    ) -> User | None:
        subject = payload.get("sub")
        if not isinstance(subject, str):
            return None
        try:
            user_id = UUID(subject)
        except ValueError:
            return await self._legacy_token_user(payload, lifetime)
        user = await self.__user_repository.get_user_by_id(user_id)
        if user is None or (
            fingerprinted and payload.get("fp") != self._credentials_fingerprint(user)
        ):
            return None
        return user

    async def _legacy_token_user(
        self, payload: dict[str, Any], lifetime: int
    ) -> User | None:
        email = payload.get("sub")
        expires = payload.get("exp")
        if not isinstance(email, str) or not isinstance(expires, int):
            return None
        issued = datetime.fromtimestamp(
            expires - lifetime + self.legacy_token_clock_skew, UTC
        )
        user = await self.__user_repository.get_user_created_before(email, issued)
        if user is None:
            return None
        fingerprint = payload.get("pwh")
        if fingerprint is not None and fingerprint != self._legacy_password_fingerprint(
            user.hashed_password
        ):
            return None
        return user

    async def _authenticate_user(self, email: EmailStr, password: str) -> User:
        user = await self.__user_repository.get_user(email)
        if user is None:
            raise AuthError("Invalid email or password", 400)
        if user.auth_method != AuthProvider.EMAIL:
            raise AuthError("Invalid auth method", 400)
        if user.hashed_password is None:
            raise AuthError("Password is invalid", 400)
        if not self._verify_password(password, user.hashed_password):
            raise AuthError("Invalid email or password", 401)
        if not user.email_verified:
            raise AuthError("Email not verified", 400)
        return user

    @staticmethod
    def terms() -> TermsOut | None:
        if (
            config.TERMS_VERSION is None
            or config.TERMS_URL is None
            or config.PRIVACY_POLICY_URL is None
        ):
            return None
        return TermsOut(
            version=config.TERMS_VERSION,
            terms_url=config.TERMS_URL,
            privacy_policy_url=config.PRIVACY_POLICY_URL,
        )

    @staticmethod
    def _accepted_terms_version(version: str | None) -> str | None:
        if config.TERMS_VERSION is None:
            return None
        if version is None:
            raise ApplicationError(
                "Accept the Terms of Service to create an account.", 400
            )
        if version != config.TERMS_VERSION:
            raise ApplicationError(
                "The Terms of Service have changed. Read the current version "
                "and accept again.",
                409,
            )
        return version

    async def handle_accept_terms(self, user_id: UUID, version: str) -> None:
        accepted_version = self._accepted_terms_version(version)
        if accepted_version is None:
            raise NotFoundError("Terms of Service are not set up")
        await self.__user_repository.accept_terms(
            user_id, accepted_version, TermsAcceptanceMethod.PROMPT
        )

    async def handle_signup(self, create_user_in: CreateUserIn) -> dict[str, str]:
        accepted_terms_version = self._accepted_terms_version(
            create_user_in.terms_version
        )
        existing_user = await self.__user_repository.get_user(create_user_in.email)
        if existing_user:
            if (
                existing_user.email_verified
                or existing_user.auth_method != AuthProvider.EMAIL
                or existing_user.hashed_password is None
                or not self._verify_password(
                    create_user_in.password, existing_user.hashed_password
                )
            ):
                return {"detail": "Please confirm your email address"}
            user = existing_user
            if accepted_terms_version is not None:
                await self.__user_repository.accept_terms(
                    user.id, accepted_terms_version, TermsAcceptanceMethod.SIGNUP
                )
        else:
            hashed_password = self._get_password_hash(create_user_in.password)

            create_user = CreateUser(
                email=create_user_in.email,
                full_name=create_user_in.full_name,
                photo=create_user_in.photo,
                hashed_password=hashed_password,
                auth_method=AuthProvider.EMAIL,
            )

            try:
                user = await self.__user_repository.create_user(
                    create_user=create_user,
                    accepted_terms_version=accepted_terms_version,
                )
            except IntegrityError as error:
                if not violates(error, "users_email_key"):
                    raise
                return {"detail": "Please confirm your email address"}

        confirmation_token = self._generate_email_confirmation_token(user)
        confirmation_link = self._get_email_confirmation_link(confirmation_token)
        try:
            await self.__emails_handler.send_activation_email(
                user.email, confirmation_link, user.full_name
            )
        except Exception as error:
            if existing_user is None:
                await self.__user_repository.delete_signup(user.id)
            raise EmailDeliveryError("Error sending confirmation email.") from error
        return {"detail": "Please confirm your email address"}

    async def handle_signin(self, user: SignInUser) -> SignInResponse:
        db_user = await self._authenticate_user(user.email, user.password)
        tokens = self._create_tokens(db_user)
        return SignInResponse(token=tokens, user_id=db_user.id)

    async def handle_refresh_token(self, refresh_token: str) -> Token:
        try:
            payload = jwt.decode(
                refresh_token, self.secret_key, algorithms=[self.algorithm]
            )
        except InvalidTokenError as err:
            raise AuthError("Invalid refresh token", 400) from err
        if payload.get("type") != "refresh":
            raise AuthError("Invalid token type", 400)
        service_user = await self._token_user(payload, self.refresh_token_expire)
        if service_user is None:
            raise AuthError("Token has been revoked", 400)
        if not await self.__token_black_list_repository.add_token(
            refresh_token, int(payload["exp"])
        ):
            raise RefreshTokenReusedError
        return self._create_tokens(service_user)

    async def update_user(self, user_id: UUID, update_user: UpdateUserIn) -> bool:
        fields = update_user.model_dump(exclude_unset=True)
        if not fields:
            return False
        if not await self.__user_repository.update_user_by_id(user_id, fields):
            raise AuthError("User not found", 404)
        return True

    async def handle_change_password(
        self, user_id: UUID, passwords: ChangePasswordIn
    ) -> Token:
        user = await self.__user_repository.get_user_by_id(user_id)
        if user is None:
            raise AuthError("User not found", 404)
        if user.auth_method != AuthProvider.EMAIL or user.hashed_password is None:
            raise AuthError("Invalid auth method", 400)
        if not self._verify_password(passwords.current_password, user.hashed_password):
            raise AuthError("Invalid current password", 400)

        hashed_password = self._get_password_hash(passwords.new_password)
        if not await self.__user_repository.update_password(user_id, hashed_password):
            raise AuthError("User not found", 404)
        return self._create_tokens(
            user.model_copy(update={"hashed_password": hashed_password})
        )

    async def handle_change_email(
        self, user_id: UUID, request: ChangeEmailIn
    ) -> dict[str, str]:
        user = await self.__user_repository.get_user_by_id(user_id)
        if user is None:
            raise AuthError("User not found", 404)
        if user.auth_method != AuthProvider.EMAIL or user.hashed_password is None:
            raise AuthError("Email is managed by your sign-in provider", 400)
        if not self._verify_password(request.current_password, user.hashed_password):
            raise AuthError("Invalid current password", 400)
        if user.email.lower() == request.new_email:
            raise AuthError("New email must differ from the current address", 400)
        if not await self.__user_repository.email_exists(request.new_email):
            token = self._generate_email_change_token(user, request.new_email)
            try:
                await self.__emails_handler.send_email_change_confirmation(
                    request.new_email,
                    self._get_email_change_link(token),
                    user.full_name,
                )
            except Exception as error:
                raise EmailDeliveryError() from error
        return {
            "detail": (
                "If this address can be used, we have sent a confirmation link to it"
            )
        }

    def _generate_email_change_token(self, user: User, new_email: EmailStr) -> str:
        return self._create_token(
            {
                "sub": str(user.id),
                "type": "email_change",
                "new_email": new_email,
                "fp": self._credentials_fingerprint(user),
                "jti": str(uuid4()),
            },
            self.email_change_token_expire,
        )

    async def handle_confirm_email_change(self, token: str) -> EmailChange | None:
        try:
            payload = jwt.decode(
                token,
                self.secret_key,
                algorithms=[self.algorithm],
                options={"require": ["exp", "sub", "new_email", "fp", "jti"]},
            )
            if payload.get("type") != "email_change":
                raise ValueError
            user_id = UUID(payload["sub"])
            new_email = payload["new_email"]
            if not isinstance(new_email, str):
                raise ValueError
        except (InvalidTokenError, ValueError, TypeError, AttributeError) as error:
            raise AuthError(
                "Email change link is expired, already used or invalid", 400
            ) from error
        user = await self.__user_repository.get_user_by_id(user_id)
        if user is not None and user.email == new_email:
            return None
        if (
            user is None
            or user.auth_method != AuthProvider.EMAIL
            or user.hashed_password is None
            or payload["fp"] != self._credentials_fingerprint(user)
        ):
            raise AuthError(
                "Email change link is expired, already used or invalid", 400
            )
        if not await self.__user_repository.change_email(
            user_id,
            user.email,
            new_email,
            user.hashed_password,
            token,
            int(payload["exp"]),
        ):
            if await self._email_change_applied(user_id, new_email):
                return None
            raise AuthError(
                "Email change link is expired, already used or invalid", 400
            )
        return EmailChange(
            old_email=user.email, new_email=new_email, full_name=user.full_name
        )

    async def _email_change_applied(self, user_id: UUID, new_email: str) -> bool:
        user = await self.__user_repository.get_user_by_id(user_id)
        return user is not None and user.email == new_email

    async def send_email_changed_notice(self, change: EmailChange) -> None:
        local, domain = change.new_email.rsplit("@", 1)
        try:
            await self.__emails_handler.send_email_changed_notice(
                change.old_email, f"{local[0]}***@{domain}", change.full_name
            )
        except Exception:
            logger.exception("Email change notice could not be delivered")

    async def handle_delete_account(self, user_id: UUID) -> None:
        await self.__user_repository.delete_user(user_id)

    async def handle_get_current_user(
        self, user_id: UUID, fingerprint: str | None = None
    ) -> CurrentUserOut:
        user = await self.__user_repository.get_current_user_by_id(user_id)
        if user is None:
            raise AuthError("User not found", 404)
        if fingerprint is not None and fingerprint != self._credentials_fingerprint(
            user
        ):
            raise AuthError("Token has been revoked", 401)
        if user.disabled:
            raise AuthError("Account is disabled", 400)
        return user

    async def handle_get_profile(self, user_id: UUID) -> CurrentUserOut:
        user = await self.handle_get_current_user(user_id)
        user.terms_acceptance_required = (
            config.TERMS_VERSION is not None
            and not await self.__user_repository.has_accepted_terms(
                user_id, config.TERMS_VERSION
            )
        )
        return user

    async def handle_logout(self, access_token: str | None, refresh_token: str) -> None:
        try:
            payload = jwt.decode(
                refresh_token, self.secret_key, algorithms=[self.algorithm]
            )
            refresh_exp = payload["exp"]

            if access_token:
                try:
                    access_payload = jwt.decode(
                        access_token, self.secret_key, algorithms=[self.algorithm]
                    )
                    await self.__token_black_list_repository.add_token(
                        access_token, access_payload["exp"]
                    )
                except InvalidTokenError:
                    pass

            await self.__token_black_list_repository.add_token(
                refresh_token, refresh_exp
            )

        except InvalidTokenError as err:
            raise AuthError("Invalid refresh token", 400) from err

    def create_oauth_state(self) -> str:
        if not self.oauth_provider:
            raise AuthError("OAuth provider is not configured for this handler", 500)
        provider = self.oauth_provider.PROVIDER_TYPE.lower()
        token = self._create_token(
            data={
                "type": "oauth_state",
                "aud": "luml-user-oauth",
                "iat": int(time()),
                "provider": provider,
                "nonce": secrets.token_urlsafe(32),
            },
            expires_delta=300,
        )
        return f"{provider}.{token}"

    def validate_oauth_state(self, state: str | None, cookie: str | None) -> None:
        if (
            not state
            or not cookie
            or not secrets.compare_digest(state.encode(), cookie.encode())
        ):
            raise AuthError("Invalid or missing OAuth state", 400)
        if not self.oauth_provider:
            raise AuthError("OAuth provider is not configured for this handler", 500)
        provider, _, token = state.partition(".")
        try:
            payload = jwt.decode(
                token,
                self.secret_key,
                algorithms=[self.algorithm],
                audience="luml-user-oauth",
                options={"require": ["exp", "iat", "aud", "nonce"]},
            )
        except InvalidTokenError as err:
            raise AuthError("Invalid or expired OAuth state", 400) from err
        if (
            payload.get("type") != "oauth_state"
            or provider != self.oauth_provider.PROVIDER_TYPE.lower()
            or payload.get("provider") != provider
        ):
            raise AuthError("Invalid OAuth state", 400)

    def get_oauth_login_url(self, state: str) -> str:
        if not self.oauth_provider:
            raise AuthError("OAuth provider is not configured for this handler", 500)
        return self.oauth_provider.login_url(state)

    async def handle_oauth(self, code: str | None) -> OAuthLogin | OAuthSignupPending:
        if not code:
            raise AuthError("OAuth callback code is missing", 400)

        if not self.oauth_provider:
            raise AuthError("OAuth provider is not configured for this handler", 500)

        async with httpx2.AsyncClient(timeout=10.0) as client:
            oauth_token = await self.oauth_provider.exchange_code_for_token(
                client, code
            )
            userinfo = await self.oauth_provider.get_user_info(client, oauth_token)

        if not userinfo.email:
            raise AuthError("Failed to retrieve user email", 400)

        if userinfo.email_verified is not True:
            raise AuthError("OAuth account email is not verified", 403)

        user = await self.__user_repository.get_user(userinfo.email)

        if user:
            update_user = UpdateUser(email=userinfo.email)

            if user.auth_method != self.oauth_provider.PROVIDER_TYPE:
                update_user.auth_method = self.oauth_provider.PROVIDER_TYPE

            if userinfo.photo_url != user.photo:
                update_user.photo = userinfo.photo_url

            await self.__user_repository.update_user(
                update_user,
                discard_terms_acceptances=(
                    user.auth_method == AuthProvider.EMAIL and not user.email_verified
                ),
            )

        if not user:
            if config.TERMS_VERSION is not None:
                return OAuthSignupPending(
                    signup_token=self._create_token(
                        data={
                            "type": "oauth_signup",
                            "aud": "luml-user-oauth-signup",
                            "provider": self.oauth_provider.PROVIDER_TYPE.lower(),
                            "email": userinfo.email,
                            "full_name": userinfo.full_name,
                            "photo": userinfo.photo_url,
                        },
                        expires_delta=self.oauth_signup_token_expire,
                    ),
                    email=userinfo.email,
                )
            user = await self.__user_repository.create_user(
                CreateUser(
                    email=userinfo.email,
                    full_name=userinfo.full_name,
                    photo=userinfo.photo_url,
                    email_verified=True,
                    auth_method=self.oauth_provider.PROVIDER_TYPE,
                    hashed_password=None,
                )
            )

        return OAuthLogin(
            token=self._create_tokens(user),
            user_id=user.id,
        )

    async def handle_oauth_signup(
        self, signup_token: str, terms_version: str
    ) -> OAuthLogin:
        if not self.oauth_provider:
            raise AuthError("OAuth provider is not configured for this handler", 500)
        try:
            payload = jwt.decode(
                signup_token,
                self.secret_key,
                algorithms=[self.algorithm],
                audience="luml-user-oauth-signup",
                options={"require": ["exp", "aud", "email"]},
            )
            if (
                payload.get("type") != "oauth_signup"
                or payload.get("provider") != self.oauth_provider.PROVIDER_TYPE.lower()
            ):
                raise ValueError
            create_user = CreateUser(
                email=payload["email"],
                full_name=payload.get("full_name"),
                photo=payload.get("photo"),
                email_verified=True,
                auth_method=self.oauth_provider.PROVIDER_TYPE,
                hashed_password=None,
            )
        except (InvalidTokenError, ValueError) as error:
            raise AuthError(
                "The sign-up session is invalid or has expired. "
                "Sign in again to start over.",
                400,
            ) from error
        accepted_terms_version = self._accepted_terms_version(terms_version)
        try:
            user = await self.__user_repository.create_user(
                create_user, accepted_terms_version=accepted_terms_version
            )
        except IntegrityError as error:
            if not violates(error, "users_email_key"):
                raise
            raise ApplicationError(
                "An account with this email already exists. Sign in to continue.",
                409,
            ) from error
        return OAuthLogin(
            token=self._create_tokens(user),
            user_id=user.id,
        )

    async def send_password_reset_email(self, email: EmailStr) -> None:
        if not (service_user := await self.__user_repository.get_user(email)):
            return
        token = self._generate_password_reset_token(service_user)
        link = self._get_password_reset_link(token)
        try:
            await self.__emails_handler.send_password_reset_email(
                email, link, service_user.full_name
            )
        except Exception as error:
            raise EmailDeliveryError() from error

    async def handle_email_confirmation(self, token: str) -> None:
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
        except InvalidTokenError as err:
            raise AuthError("Invalid token", 400) from err
        if payload.get("type") != "email_confirmation":
            raise AuthError("Invalid token type", 400)
        service_user = await self._token_user(
            payload, self.email_confirmation_token_expire, fingerprinted=False
        )
        if service_user is None:
            raise AuthError("Invalid token", 400)
        if service_user.email_verified:
            return
        await self.__user_repository.update_user_by_id(
            service_user.id, {"email_verified": True}
        )

    async def handle_reset_password(self, token: str, new_password: str) -> None:
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
        except InvalidTokenError as err:
            raise AuthError("Invalid token", 400) from err
        if payload.get("type") != "password_reset":
            raise AuthError("Invalid token type", 400)
        service_user = await self._token_user(payload, self.password_reset_token_expire)
        if service_user is None:
            raise AuthError("Invalid token", 400)
        if not await self.__user_repository.update_password(
            service_user.id,
            self._get_password_hash(new_password),
            reset_token=(token, int(payload["exp"])),
        ):
            raise AuthError("Token has been revoked", 400)

    async def is_token_blacklisted(self, token: str) -> bool:
        return await self.__token_black_list_repository.is_token_blacklisted(token)
