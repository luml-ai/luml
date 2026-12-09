from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from luml.handlers.agent_secrets import AgentSecretHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.schemas.agent_secrets import (
    AgentSecretsGiveIn,
    GivenSecret,
    OrganizationSecret,
    OrganizationSecretCreateIn,
    OrganizationSecretUpdateIn,
    OwnSecret,
    SecretCreateIn,
    SecretUpdateIn,
)

agent_secrets_router = APIRouter(
    prefix="/{organization_id}",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key"]))],
    responses=endpoint_responses,
    tags=["organizations-secrets"],
)
secret_handler = AgentSecretHandler()


@agent_secrets_router.get("/secrets")
async def list_organization_secrets(
    request: Request, organization_id: UUID
) -> list[OrganizationSecret]:
    return await secret_handler.list_organization_secrets(
        request.user.id, organization_id
    )


@agent_secrets_router.post("/secrets", status_code=status.HTTP_201_CREATED)
async def create_organization_secret(
    request: Request, organization_id: UUID, data: OrganizationSecretCreateIn
) -> OrganizationSecret:
    return await secret_handler.create_organization_secret(
        request.user.id, organization_id, data
    )


@agent_secrets_router.get("/secrets/{secret_id}")
async def get_organization_secret(
    request: Request, organization_id: UUID, secret_id: UUID
) -> OrganizationSecret:
    return await secret_handler.get_organization_secret(
        request.user.id, organization_id, secret_id
    )


@agent_secrets_router.patch("/secrets/{secret_id}")
async def update_organization_secret(
    request: Request,
    organization_id: UUID,
    secret_id: UUID,
    data: OrganizationSecretUpdateIn,
) -> OrganizationSecret:
    return await secret_handler.update_organization_secret(
        request.user.id, organization_id, secret_id, data
    )


@agent_secrets_router.delete(
    "/secrets/{secret_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_organization_secret(
    request: Request, organization_id: UUID, secret_id: UUID
) -> None:
    await secret_handler.delete_organization_secret(
        request.user.id, organization_id, secret_id
    )


@agent_secrets_router.get("/agents/{agent_id}/secrets")
async def list_agent_secrets(
    request: Request, organization_id: UUID, agent_id: UUID
) -> list[GivenSecret]:
    return await secret_handler.list_given(request.user.id, organization_id, agent_id)


@agent_secrets_router.post("/agents/{agent_id}/secrets")
async def give_agent_secrets(
    request: Request, organization_id: UUID, agent_id: UUID, data: AgentSecretsGiveIn
) -> list[GivenSecret]:
    return await secret_handler.give(request.user.id, organization_id, agent_id, data)


@agent_secrets_router.delete(
    "/agents/{agent_id}/secrets/{secret_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def take_agent_secret(
    request: Request, organization_id: UUID, agent_id: UUID, secret_id: UUID
) -> None:
    await secret_handler.take(request.user.id, organization_id, agent_id, secret_id)


@agent_secrets_router.get("/agents/{agent_id}/own-secrets")
async def list_own_secrets(
    request: Request, organization_id: UUID, agent_id: UUID
) -> list[OwnSecret]:
    return await secret_handler.list_own(request.user.id, organization_id, agent_id)


@agent_secrets_router.post(
    "/agents/{agent_id}/own-secrets", status_code=status.HTTP_201_CREATED
)
async def create_own_secret(
    request: Request, organization_id: UUID, agent_id: UUID, data: SecretCreateIn
) -> OwnSecret:
    return await secret_handler.create_own(
        request.user.id, organization_id, agent_id, data
    )


@agent_secrets_router.patch("/agents/{agent_id}/own-secrets/{secret_id}")
async def update_own_secret(
    request: Request,
    organization_id: UUID,
    agent_id: UUID,
    secret_id: UUID,
    data: SecretUpdateIn,
) -> OwnSecret:
    return await secret_handler.update_own(
        request.user.id, organization_id, agent_id, secret_id, data
    )


@agent_secrets_router.delete(
    "/agents/{agent_id}/own-secrets/{secret_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_own_secret(
    request: Request, organization_id: UUID, agent_id: UUID, secret_id: UUID
) -> None:
    await secret_handler.delete_own(
        request.user.id, organization_id, agent_id, secret_id
    )
