from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class TermsAcceptanceMethod(StrEnum):
    SIGNUP = "signup"
    PROMPT = "prompt"


class TermsOut(BaseModel):
    version: str
    terms_url: str
    privacy_policy_url: str


class TermsAcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1, max_length=64)
