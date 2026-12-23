from __future__ import annotations

import os
import re
from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING
from uuid import UUID

from luml.inspect._results import DEFAULT_LIMIT, Page, Row, check_limit, page

if TYPE_CHECKING:
    from luml_api import LumlClient

COLLECTION_URI = "luml://ORGANIZATION_ID/ORBIT_ID/COLLECTION_ID"
ARTIFACT_URI = COLLECTION_URI + "/ARTIFACT_ID"


@contextmanager
def platform(
    source: str, *, collection: bool = False
) -> Generator[tuple[LumlClient, str]]:
    try:
        from luml_api import (
            APIConnectionError,
            APIStatusError,
            FileDownloadError,
            LumlAPIError,
            LumlClient,
        )
    except ImportError:
        raise ImportError(
            "Install luml-sdk[inspect] to inspect remote artifacts"
        ) from None

    parts = source.removeprefix("luml://").split("/")
    try:
        if not source.startswith("luml://") or len(parts) != (3 if collection else 4):
            raise ValueError
        ids = [str(UUID(part)) for part in parts]
    except ValueError:
        raise ValueError(
            f"Expected {COLLECTION_URI if collection else ARTIFACT_URI}"
        ) from None
    token = os.environ.get("LUML_WORK_TOKEN")
    if token is not None and not re.fullmatch(r"work_[A-Za-z0-9_-]+", token):
        raise ValueError("Invalid LUML_WORK_TOKEN")
    try:
        with LumlClient(
            api_key=token,
            organization=ids[0],
            orbit=ids[1],
            collection=ids[2],
            scope_to_orbit=True,
        ) as client:
            yield client, ids[-1]
    except APIConnectionError:
        raise RuntimeError("Cannot connect to the platform") from None
    except APIStatusError as error:
        raise RuntimeError(
            f"Platform request failed (HTTP {error.status_code})"
        ) from None
    except FileDownloadError as error:
        raise RuntimeError(str(error)) from None
    except LumlAPIError as error:
        raise RuntimeError(error.message) from None


def list_artifacts(source: str, *, limit: int = DEFAULT_LIMIT) -> Page:
    """List a remote collection, counting omitted artifacts across every page."""
    check_limit(limit)
    rows: list[Row] = []
    total = 0
    with platform(source, collection=True) as (client, _):
        for total, artifact in enumerate(client.artifacts.list_all(), 1):
            if total <= limit:
                rows.append(
                    {
                        "id": artifact.id,
                        "kind": artifact.type,
                        "name": artifact.name,
                        "size": artifact.size,
                        "tags": artifact.tags or [],
                        "status": artifact.status,
                    }
                )
    return page(rows, limit, total)


def lineage(source: str, *, limit: int = DEFAULT_LIMIT) -> Row:
    """Return a remote artifact's graph, preserving platform truncation."""
    check_limit(limit)
    with platform(source) as (client, artifact_id):
        graph = client.artifacts.get_lineage(artifact_id)
    return {
        "focal_artifact_id": graph.focal_artifact_id,
        "truncated": graph.truncated,
        "nodes": page(
            [node.model_dump(exclude={"data", "x", "y"}) for node in graph.nodes],
            limit,
        ),
        "edges": page([edge.model_dump() for edge in graph.edges], limit),
    }
