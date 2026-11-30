import contextlib
import json
import logging
import os
from pathlib import Path

import httpx2
import keyring
import keyring.errors

from lumlflow.infra.exceptions import ApplicationError, luml_api_key_invalid
from lumlflow.schemas.auth import ApiKeyCredentials, SetApiKey
from lumlflow.settings import get_config

logger = logging.getLogger(__name__)


class AuthHandler:
    _KEYRING_SERVICE = "lumlflow"
    _LUML_JSON_PATH = Path.home() / ".luml.json"

    def get_stored_credentials(self) -> ApiKeyCredentials:
        with contextlib.suppress(
            keyring.errors.KeyringError, keyring.errors.NoKeyringError
        ):
            api_key = keyring.get_password(self._KEYRING_SERVICE, "api_key")
            if api_key:
                return ApiKeyCredentials(api_key=api_key)

        if self._LUML_JSON_PATH.exists():
            with contextlib.suppress(OSError, json.JSONDecodeError):
                data = json.loads(self._LUML_JSON_PATH.read_text())
                api_key = data.get("api_key")
                if api_key:
                    return ApiKeyCredentials(api_key=api_key)

        return ApiKeyCredentials(api_key=get_config().LUML_API_KEY)

    def has_api_key(self) -> bool:
        creds = self.get_stored_credentials()
        return creds.api_key is not None

    def _write_api_key_to_file(self, api_key: str):
        payload = json.dumps({"api_key": api_key}, indent=2)
        fd = os.open(self._LUML_JSON_PATH, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as stream:
                fd = -1
                stream.truncate(0)
                stream.write(payload)
        finally:
            if fd != -1:
                os.close(fd)

    def save_credentials(self, api_key: str) -> None:
        try:
            keyring.set_password(self._KEYRING_SERVICE, "api_key", api_key)
            return
        except (keyring.errors.KeyringError, keyring.errors.NoKeyringError) as e:
            logger.warning(
                f"Keyring unavailable, falling back to file storage: {str(e)}"
            )

        try:
            self._write_api_key_to_file(api_key)
        except OSError as e:
            logger.error(f"Failed to write credentials to file: {str(e)}")
            raise

    def set_api_key(self, data: SetApiKey) -> None:
        base_url = get_config().LUML_BASE_URL
        try:
            with httpx2.Client() as client:
                response = client.get(
                    f"{base_url}/v1/auth/api-keys/validate",
                    headers={"Authorization": f"Bearer {data.api_key}"},
                    timeout=10,
                )
        except Exception as e:
            # Keep the target URL and the underlying error visible —
            # "unreachable" is usually a stale LUML_BASE_URL override, a
            # proxy env var, or a malformed pasted key, and the user can
            # only tell those apart from the cause.
            raise ApplicationError(
                f"Could not reach LUML platform at {base_url} "
                f"({type(e).__name__}: {e})",
                502,
            ) from e

        if response.status_code == 204:
            self.save_credentials(data.api_key)
            return
        if response.status_code in (401, 403):
            raise luml_api_key_invalid()
        raise ApplicationError(response.text, response.status_code)
