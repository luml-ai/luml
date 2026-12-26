import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class Token(BaseModel):
    access_token: str
    token_type: str
    refresh_token: str | None = None


class UserInfo(BaseModel):
    email: EmailStr | None = None
    full_name: str
    photo_url: str | None = None
    email_verified: bool | None = None
    hosted_domain: str | None = None


class OAuthLogin(BaseModel):
    token: Token
    user_id: uuid.UUID


class OAuthSignupPending(BaseModel):
    detail: str = "Accept the Terms of Service to create your account"
    signup_token: str
    email: EmailStr


class OAuthSignupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signup_token: str = Field(min_length=1, max_length=8192)
    terms_version: str = Field(min_length=1, max_length=64)


class ForgotPasswordIn(BaseModel):
    email: EmailStr = Field(max_length=254)
