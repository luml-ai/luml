from abc import ABC, abstractmethod
from collections.abc import Callable, Generator

import httpx2

from luml_api._exceptions import FileDownloadError
from luml_api._types import PartDetails
from luml_api.utils.progress import BaseProgressHandler, PrintProgressHandler


class BaseFileHandler(ABC):
    """Abstract base class for file upload/download handlers."""

    on_progress: BaseProgressHandler | None = None
    write_headers: dict[str, str] | None = None

    @staticmethod
    def _calculate_optimal_chunk_size(file_size: int) -> int:
        if file_size < 10485760:  # 10mb
            return 1048576  # 1mb
        if file_size < 52428800:  # 50mb
            return 4194304  # 4mb
        if file_size < 104857600:  # 100mb
            return 16777216  # 16mb
        if file_size < 524288000:  # 500mb
            return 67108864  # 64mb
        if file_size < 1073741824:  # 1gb
            return 134217728  # 128mb
        if file_size < 5368709120:  # 5gb
            return 268435456  # 256mb
        return 268435456  # 256mb

    def create_progress_bar(
        self, total_size: int, file_name: str = ""
    ) -> Callable[[int], None]:
        handler = (
            self.on_progress if self.on_progress is not None else PrintProgressHandler()
        )
        self._active_progress = handler
        handler.start(file_name, total_size)
        return handler.update

    def finish_progress(self) -> None:
        if hasattr(self, "_active_progress"):
            self._active_progress.finish()

    def create_file_generator(
        self,
        file_path: str,
        file_size: int,
        update_progress: Callable[[int], None],
        chunk_size: int | None = None,
    ) -> Generator[bytes, None, None]:
        chunk_size = (
            self._calculate_optimal_chunk_size(file_size)
            if chunk_size is None
            else chunk_size
        )

        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                update_progress(len(chunk))
                yield chunk

    @abstractmethod
    def upload_simple(
        self,
        url: str,
        file_path: str,
        file_size: int,
        file_name: str = "",
    ) -> httpx2.Response:
        pass

    @abstractmethod
    def upload_multipart(
        self,
        parts: list[PartDetails],
        complete_url: str,
        file_size: int,
        file_path: str,
        file_name: str = "",
        upload_id: str | None = None,
    ) -> httpx2.Response:
        pass

    def initiate_multipart_upload(self, initiate_url: str | None) -> str | None:
        return None

    def download_file_with_progress(
        self, url: str, file_path: str, file_name: str = ""
    ) -> str:
        try:
            timeout = httpx2.Timeout(connect=30.0, read=300.0, write=60.0, pool=30.0)

            with httpx2.stream("GET", url, timeout=timeout) as response:
                response.raise_for_status()

                total_size = int(response.headers.get("content-length", 0))
                update_progress = self.create_progress_bar(total_size, file_name)

                chunk_size = self._calculate_optimal_chunk_size(total_size)

                with open(file_path, "wb") as f:
                    for chunk in response.iter_bytes(chunk_size=chunk_size):
                        f.write(chunk)
                        update_progress(len(chunk))

                self.finish_progress()
            return file_path
        except Exception as error:
            self.finish_progress()
            raise FileDownloadError(f" Error: {error}") from error

    @staticmethod
    def delete_file(url: str) -> bool:
        try:
            response = httpx2.delete(url, timeout=60.0)
        except Exception:  # noqa: BLE001
            return False
        return response.is_success or response.status_code == 404

    @staticmethod
    async def delete_file_async(url: str) -> bool:
        try:
            async with httpx2.AsyncClient(timeout=60.0) as client:
                response = await client.delete(url)
        except Exception:  # noqa: BLE001
            return False
        return response.is_success or response.status_code == 404
