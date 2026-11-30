import httpx2
from luml.experiments.tracker import ExperimentTracker
from luml_api._client import LumlClient
from luml_api._exceptions import (
    AuthenticationError,
    LumlAPIError,
    ResourceNotFoundError,
)

from lumlflow.handlers.auth import AuthHandler
from lumlflow.infra.exceptions import (
    ApplicationError,
    CodedError,
    luml_api_key_invalid,
    luml_api_key_missing,
)
from lumlflow.settings import config, get_tracker


class BaseLumlHandler:
    __auth = AuthHandler()

    def __init__(self, tracker: ExperimentTracker | None = None) -> None:
        self.tracker = tracker or get_tracker()

    def _get_luml_client(
        self,
        organization_id: str | None = None,
        orbit_id: str | None = None,
        collection_id: str | None = None,
    ) -> LumlClient:
        creds = self.__auth.get_stored_credentials()
        if not creds.api_key:
            raise luml_api_key_missing()
        try:
            # The client validates its defaults against the API as it is
            return LumlClient(
                base_url=config.LUML_BASE_URL,
                api_key=creds.api_key,
                organization=organization_id,
                orbit=orbit_id,
                collection=collection_id,
            )
        except ResourceNotFoundError as e:
            raise ApplicationError(str(e), status_code=422) from e
        except httpx2.TransportError as e:
            raise unreachable_luml(e) from e
        except LumlAPIError as e:
            raise luml_refused(e) from e


def luml_refused(failure: LumlAPIError) -> ApplicationError:
    if isinstance(failure, AuthenticationError):
        return luml_api_key_invalid()
    return ApplicationError(
        f"LUML at {config.LUML_BASE_URL} did not answer as expected: "
        f"{failure.message if hasattr(failure, 'message') else failure}",
        status_code=502,
    )


def unreachable_luml(failure: httpx2.TransportError) -> ApplicationError:
    reason = str(failure) or type(failure).__name__
    return ApplicationError(
        f"LUML at {config.LUML_BASE_URL} is not reachable ({reason}). "
        "Check LUML_BASE_URL or start the LUML backend.",
        status_code=503,
    )


def upload_failure(failure: Exception) -> tuple[str, str | None]:
    """The message and error code an upload job reports for `failure`.

    A key LUML rejected mid-upload carries the same code as one rejected on
    save, so the UI can ask for a new key instead of showing the raw error."""

    if isinstance(failure, AuthenticationError):
        failure = luml_api_key_invalid()
    if isinstance(failure, CodedError):
        return failure.message, failure.code
    return str(failure), None
