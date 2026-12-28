class PlatformError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        detail: object = None,
    ) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(message)


class PlatformRefusal(PlatformError):
    pass


class AuthenticationFailure(PlatformError):
    pass


class LegacyAddressRequired(PlatformRefusal):
    pass


class RateLimited(PlatformError):
    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None,
        status_code: int | None = None,
        detail: object = None,
    ) -> None:
        self.retry_after = retry_after
        super().__init__(message, status_code=status_code, detail=detail)


PlatformAuthenticationError = AuthenticationFailure
PlatformRefusalError = PlatformRefusal
