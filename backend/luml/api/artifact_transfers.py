from collections.abc import AsyncIterator
from typing import Annotated

import httpx2
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse

from luml.handlers.artifacts import ArtifactHandler
from luml.infra.artifact_transfers import ArtifactTransfer
from luml.infra.exceptions import BucketConnectionError

artifact_transfer_router = APIRouter(prefix="/artifact-transfers")
artifacts = ArtifactHandler()


async def storage_connection() -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(timeout=60) as client:
        yield client


@artifact_transfer_router.get("/{token}")
@artifact_transfer_router.put("/{token}")
@artifact_transfer_router.post("/{token}")
async def transfer_artifact(
    request: Request,
    token: str,
    client: Annotated[httpx2.AsyncClient, Depends(storage_connection)],
) -> Response:
    transfer = ArtifactTransfer.verify(token, request.method)
    url = await artifacts.resolve_transfer(transfer)
    forwarded = (
        ("content-length", "content-type", "x-ms-blob-type")
        if transfer.method != "GET"
        else ("range",)
    )
    headers = {
        name: request.headers[name] for name in forwarded if name in request.headers
    }
    if not transfer.part and (
        transfer.method == "PUT" or transfer.upstream is not None
    ):
        # A concurrent retry must never overwrite the first successful upload.
        headers["if-none-match"] = "*"
    has_body = transfer.method == "PUT" or transfer.upstream is not None
    upstream = client.build_request(
        transfer.method,
        url,
        headers=headers,
        content=request.stream() if has_body else None,
    )
    try:
        response = await client.send(upstream, stream=True)
    except httpx2.HTTPError:
        raise BucketConnectionError("Artifact transfer failed") from None
    if not response.is_success:
        return Response(status_code=response.status_code if response.is_error else 502)
    headers = {
        name: response.headers[name]
        for name in (
            "content-length",
            "content-range",
            "etag",
            "accept-ranges",
            "content-encoding",
        )
        if name in response.headers
    }
    headers.update({"cache-control": "no-store", "content-disposition": "attachment"})
    return StreamingResponse(
        response.aiter_raw(),
        status_code=response.status_code,
        media_type="application/octet-stream",
        headers=headers,
    )
