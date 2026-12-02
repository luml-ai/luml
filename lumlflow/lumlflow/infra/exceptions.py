from fastapi import status


class ApplicationError(Exception):
    def __init__(
        self,
        message: str = "Application error",
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class NotFound(ApplicationError):
    def __init__(self, message: str = "Not Found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class CodedError(ApplicationError):
    """Answered as `{"detail": {"code", "message"}}` so clients can map `code` to a
    typed error."""

    def __init__(self, code: str, message: str, status_code: int) -> None:
        self.code = code
        super().__init__(message, status_code)


LUML_API_KEY_MISSING = "luml-api-key-missing"
LUML_API_KEY_INVALID = "luml-api-key-invalid"


class LumlApiKeyError(CodedError):
    """The stored LUML API key is missing, or LUML rejected it.

    Answered as 422, never 401: a 401 from Flow means its own session token
    was refused, and the UI asks for that token instead of a LUML key."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, 422)


def luml_api_key_missing() -> LumlApiKeyError:
    return LumlApiKeyError(LUML_API_KEY_MISSING, "LUML API key is not set")


def luml_api_key_invalid() -> LumlApiKeyError:
    return LumlApiKeyError(LUML_API_KEY_INVALID, "LUML API key is not valid")
