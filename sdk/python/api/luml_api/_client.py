import os
from abc import ABC, abstractmethod
from functools import cached_property
from typing import TYPE_CHECKING

from httpx2 import URL, Request

from luml_api._base_client import AsyncBaseClient, SyncBaseClient
from luml_api._exceptions import (
    CollectionResourceNotFoundError,
    ConfigurationError,
    LumlAPIError,
    OrbitResourceNotFoundError,
    OrganizationResourceNotFoundError,
)
from luml_api._types import is_uuid

if TYPE_CHECKING:
    from luml_api.resources.agent_secrets import (
        AgentSecretResource,
        AsyncAgentSecretResource,
    )
    from luml_api.resources.artifacts import (
        ArtifactResource,
        AsyncArtifactResource,
    )
    from luml_api.resources.bucket_secrets import (
        AsyncBucketSecretResource,
        BucketSecretResource,
    )
    from luml_api.resources.collections import (
        AsyncCollectionResource,
        CollectionResource,
    )
    from luml_api.resources.deployments import (
        AsyncDeploymentResource,
        DeploymentResource,
    )
    from luml_api.resources.flows import AsyncFlowResource, FlowResource
    from luml_api.resources.live_sessions import (
        AsyncLiveSessionResource,
        LiveSessionResource,
    )
    from luml_api.resources.orbits import AsyncOrbitResource, OrbitResource
    from luml_api.resources.organizations import (
        AsyncOrganizationResource,
        OrganizationResource,
    )
    from luml_api.resources.relays import AsyncRelayResource, RelayResource
    from luml_api.resources.satellites import (
        AsyncSatelliteResource,
        SatelliteResource,
    )
    from luml_api.resources.skills import AsyncSkillResource, SkillResource
    from luml_api.resources.tracks import AsyncTrackResource, TrackResource


class LumlClientBase(ABC):
    """Base class for Luml API clients."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None) -> None:
        if base_url is None:
            base_url = os.environ.get("LUML_BASE_URL")
        if base_url is None:
            base_url = "https://api.luml.ai"

        self._base_url: URL = URL(base_url)

        if api_key is None:
            api_key = os.environ.get("LUML_API_KEY")
        if api_key is None:
            raise LumlAPIError(
                "The api_key client option must be set either by "
                "passing api_key to the client or "
                "by setting the LUML_API_KEY environment variable"
            )
        self._api_key = api_key

        self._organization: str | None = None
        self._orbit: str | None = None
        self._collection: str | None = None

    @staticmethod
    def _validate_default_resource(
        entity_value: str | None,
        entities: list,
        exception_class: type[Exception],
    ) -> str | None:
        if not entity_value:
            entities_list = (
                list(entities) if not isinstance(entities, list) else entities
            )
            return entities_list[0].id if len(entities_list) == 1 else None

        entities_iter = (
            iter(entities) if not isinstance(entities, list) else iter(entities)
        )

        if is_uuid(entity_value):
            entity = next((e for e in entities_iter if e.id == entity_value), None)
        elif isinstance(entity_value, str):
            entity = next((e for e in entities_iter if e.name == entity_value), None)
        else:
            entity = None

        if not entity:
            entities_list = (
                list(entities) if not isinstance(entities, list) else entities
            )
            raise exception_class(entity_value, entities_list)
        return entity.id

    @abstractmethod
    def _validate_organization(self, org_value: str | None) -> str | None:
        raise NotImplementedError()

    @abstractmethod
    def _validate_orbit(self, orbit_value: str | None) -> str | None:
        raise NotImplementedError()

    @abstractmethod
    def _validate_collection(self, collection_value: str | None) -> str | None:
        raise NotImplementedError()

    @property
    def organization(self) -> str | None:
        return self._organization

    @organization.setter
    def organization(self, organization: str | None) -> None:
        self._organization = organization

    @property
    def orbit(self) -> str | None:
        return self._orbit

    @orbit.setter
    def orbit(self, orbit: str | None) -> None:
        self._orbit = orbit

    @property
    def collection(self) -> str | None:
        return self._collection

    @collection.setter
    def collection(self, collection: str | None) -> None:
        self._collection = collection

    @property
    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    @cached_property
    @abstractmethod
    def organizations(self) -> "OrganizationResource | AsyncOrganizationResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def bucket_secrets(self) -> "BucketSecretResource | AsyncBucketSecretResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def orbits(self) -> "OrbitResource | AsyncOrbitResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def collections(self) -> "CollectionResource | AsyncCollectionResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def artifacts(self) -> "ArtifactResource | AsyncArtifactResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def tracks(self) -> "TrackResource | AsyncTrackResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def skills(self) -> "SkillResource | AsyncSkillResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def agent_secrets(self) -> "AgentSecretResource | AsyncAgentSecretResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def deployments(self) -> "DeploymentResource | AsyncDeploymentResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def satellites(self) -> "SatelliteResource | AsyncSatelliteResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def live_sessions(self) -> "LiveSessionResource | AsyncLiveSessionResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def flows(self) -> "FlowResource | AsyncFlowResource":
        raise NotImplementedError()

    @cached_property
    @abstractmethod
    def relays(self) -> "RelayResource | AsyncRelayResource":
        raise NotImplementedError()


class AsyncLumlClient(LumlClientBase, AsyncBaseClient):
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        max_retries: int = 2,
    ) -> None:
        """
        Async client for interacting with the Luml platform API.

        Parameters:
            base_url: Base URL of the Luml API.
                Defaults to production Luml Api URL: https://api.luml.ai.
                Can also be set in env with name LUML_BASE_URL
            api_key: Your Luml API key for authentication.
                Can also be set in env with name LUML_API_KEY
            max_retries: How many times a request is sent again when the
                platform did not process it: a 429 for every method, and a
                502, a 503 or a failed connection for a GET. The client waits
                for `Retry-After` when it is 60 seconds or less and raises at
                once when it is longer; without it the wait grows from 0.5 to
                8 seconds. Defaults to 2; 0 turns retries off.

        Attributes:
            organizations: Interface for managing experiments.
            orbits: Interface for managing orbits.
            collections: Interface for managing collections.
            bucket_secrets: Interface for managing bucket secrets.
            artifacts: Interface for managing Artifacts.
            tracks: Interface for managing Tracks.
            skills: Interface for managing skills of the organization and agents.
            agent_secrets: Interface for managing secrets of the organization's
                agents.

        Raises:
            AuthenticationError: If API key is invalid or missing.
            ConfigurationError: If required configuration is missing.
            OrganizationResourceNotFoundError: If organization not found
                by ID or name passed for client configuration.
            OrbitResourceNotFoundError: If orbit not found by ID or name
                passed for client configuration
            CollectionResourceNotFoundError: If collection not found by ID or
                name passed for client configuration

        Example:
        ```python
        luml = LumlClient(
            api_key="luml_your_api_key",
            organization="0199c455-21ec-7c74-8efe-41470e29bae5",
            orbit="0199c455-21ed-7aba-9fe5-5231611220de"
        )

        luml = LumlClient(
            api_key="luml_your_api_key",
            organization="My Personal Organization",
            orbit="Default Orbit"
        )
        ```

        Note:
            Default resource configuration is optional. If no values are provided during
            client initialization and you have only one organization, orbit,
            or collection, the appropriate resource will be automatically set as default

            Hierarchy constraints:

            - Cannot set default orbit without setting default organization first
            - Cannot set default collection without setting default orbit first
            - Default orbit must belong to the default organization
            - Default collection must belong to the default orbit

            You can change default resource after client inizialization
            ``luml.organization=4``.
        """

        LumlClientBase.__init__(self, base_url=base_url, api_key=api_key)
        AsyncBaseClient.__init__(self, base_url=self._base_url, max_retries=max_retries)

    async def setup_config(
        self,
        *,
        organization: str | None = None,
        orbit: str | None = None,
        collection: str | None = None,
    ) -> None:
        """
        Method for setting default values for AsyncLumlClient

        Args:
            organization: Default organization to use for operations.
                Can be set by organization ID or name.
            orbit: Default orbit to use for operations.
                Can be set by organization ID or name.
            collection: Default collection to use for operations.
                Can be set by organization ID or name.

        Example:
        ```python
        luml = AsyncLumlClient(api_key="luml_api_key")
        async def main():
            await luml.setup_config(
                "0199c455-21ec-7c74-8efe-41470e29bae5",
                "0199c455-21ed-7aba-9fe5-5231611220de",
                "0199c455-21ee-74c6-b747-19a82f1a1e75"
            )
        ```
        """
        self._organization = await self._validate_organization(organization)
        self._orbit = await self._validate_orbit(orbit)
        self._collection = await self._validate_collection(collection)

    async def _validate_organization(
        self, org_value: str | None
    ) -> str | None:  # ty: ignore[incompatible-method-override]
        all_organizations = await self.organizations.list()
        return self._validate_default_resource(
            org_value, all_organizations, OrganizationResourceNotFoundError
        )

    async def _validate_orbit(
        self, orbit_value: str | None
    ) -> str | None:  # ty: ignore[incompatible-method-override]
        if not orbit_value and not self._organization:
            return None

        all_orbits = await self.orbits.list()

        if not self._organization and orbit_value:
            raise ConfigurationError(
                "Orbit",
                "Default organization must be set before setting default orbit.",
                all_values=all_orbits,
            )
        return self._validate_default_resource(
            orbit_value, all_orbits, OrbitResourceNotFoundError
        )

    async def _validate_collection_by_name(self, collection_value: str) -> str | None:
        collections_result = await self.collections.list(search=collection_value)
        if len(collections_result.items) == 1:
            collection = collections_result.items[0]
            return collection.id if collection.name == collection_value else None
        if len(collections_result.items) > 1:
            exact_matches = [
                collection
                async for collection in self.collections.list_all(
                    search=collection_value
                )
                if collection.name == collection_value
            ]
            if len(exact_matches) == 1:
                return exact_matches[0].id
            if len(exact_matches) > 1:
                raise CollectionResourceNotFoundError(
                    f"'{collection_value}' "
                    f"(multiple collections with this name found, use collection ID)",
                    all_values=exact_matches,
                    has_more=False,
                )
        return None

    async def _validate_collection(
        self, collection_value: str | None
    ) -> str | None:  # ty: ignore[incompatible-method-override]
        if not collection_value and (not self._organization or not self._orbit):
            return None

        if (not self._organization or not self._orbit) and collection_value:
            collections_result = await self.collections.list()
            raise ConfigurationError(
                "Collection",
                "Default organization and orbit must be "
                "set before setting default collection.",
                all_values=collections_result.items,
                has_more=collections_result.cursor is not None,
            )

        if not collection_value:
            collections_result = await self.collections.list(limit=2)
            if len(collections_result.items) == 0:
                return None
            if len(collections_result.items) == 1 and collections_result.cursor is None:
                return collections_result.items[0].id
            return None

        if is_uuid(collection_value):
            async for collection in self.collections.list_all():
                if collection.id == collection_value:
                    return collection.id
        else:
            return await self._validate_collection_by_name(collection_value)

        collections_result = await self.collections.list()
        raise CollectionResourceNotFoundError(
            collection_value,
            all_values=collections_result.items,
            has_more=collections_result.cursor is not None,
        )

    @cached_property
    def organizations(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncOrganizationResource":
        """Organizations interface."""
        from luml_api.resources.organizations import AsyncOrganizationResource

        return AsyncOrganizationResource(self)

    @cached_property
    def bucket_secrets(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncBucketSecretResource":
        """Bucket Secrets interface."""
        from luml_api.resources.bucket_secrets import AsyncBucketSecretResource

        return AsyncBucketSecretResource(self)

    @cached_property
    def orbits(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncOrbitResource":
        """Orbits interface."""
        from luml_api.resources.orbits import AsyncOrbitResource

        return AsyncOrbitResource(self)

    @cached_property
    def collections(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncCollectionResource":
        """Collections interface."""
        from luml_api.resources.collections import AsyncCollectionResource

        return AsyncCollectionResource(self)

    @cached_property
    def artifacts(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncArtifactResource":
        """Artifacts interface."""
        from luml_api.resources.artifacts import AsyncArtifactResource

        return AsyncArtifactResource(self)

    @cached_property
    def tracks(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncTrackResource":
        """Tracks interface."""
        from luml_api.resources.tracks import AsyncTrackResource

        return AsyncTrackResource(self)

    @cached_property
    def skills(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncSkillResource":
        """Skills of the organization and of its agents."""
        from luml_api.resources.skills import AsyncSkillResource

        return AsyncSkillResource(self)

    @cached_property
    def agent_secrets(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncAgentSecretResource":
        """Secrets of the organization for agents, and agents' own secrets."""
        from luml_api.resources.agent_secrets import AsyncAgentSecretResource

        return AsyncAgentSecretResource(self)

    @cached_property
    def deployments(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncDeploymentResource":
        """Deployments and their monitoring."""
        from luml_api.resources.deployments import AsyncDeploymentResource

        return AsyncDeploymentResource(self)

    @cached_property
    def satellites(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncSatelliteResource":
        """Satellites and their advertised operations."""
        from luml_api.resources.satellites import AsyncSatelliteResource

        return AsyncSatelliteResource(self)

    @cached_property
    def live_sessions(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncLiveSessionResource":
        """Live sessions exposed through a relay."""
        from luml_api.resources.live_sessions import AsyncLiveSessionResource

        return AsyncLiveSessionResource(self)

    @cached_property
    def flows(self) -> "AsyncFlowResource":  # ty: ignore[incompatible-mutable-override]
        """Flows on the orbit's Flow page, each served through a live session."""
        from luml_api.resources.flows import AsyncFlowResource

        return AsyncFlowResource(self)

    @cached_property
    def relays(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AsyncRelayResource":
        """Relays that serve live sessions."""
        from luml_api.resources.relays import AsyncRelayResource

        return AsyncRelayResource(self)


class LumlClient(LumlClientBase, SyncBaseClient):
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        organization: str | None = None,
        orbit: str | None = None,
        collection: str | None = None,
        *,
        scope_to_orbit: bool = False,
        max_retries: int = 2,
    ) -> None:
        """
        Client for interacting with the Luml platform API.

        Parameters:
            base_url: Base URL of the Luml API.
                Defaults to production Luml Api URL: https://api.luml.ai.
                Can also be set in env with name LUML_BASE_URL
            api_key: Your Luml API key for authentication.
                Can also be set in env with name LUML_API_KEY
            organization: Default organization to use for operations.
                Can be set by organization ID or name.
            orbit: Default orbit to use for operations.
                Can be set by organization ID or name.
            collection: Default collection to use for operations.
                Can be set by organization ID or name.
            scope_to_orbit: Use explicit IDs without account discovery and
                restrict requests to this orbit. Always on for Prisma work tokens.
            max_retries: How many times a request is sent again when the
                platform did not process it: a 429 for every method, and a
                502, a 503 or a failed connection for a GET. The client waits
                for `Retry-After` when it is 60 seconds or less and raises at
                once when it is longer; without it the wait grows from 0.5 to
                8 seconds. Defaults to 2; 0 turns retries off.

        Attributes:
            organizations: Interface for managing experiments.
            orbits: Interface for managing orbits.
            collections: Interface for managing collections.
            bucket_secrets: Interface for managing bucket secrets.
            artifacts: Interface for managing Artifacts.
            tracks: Interface for managing Tracks.
            skills: Interface for managing skills of the organization and agents.
            agent_secrets: Interface for managing secrets of the organization's
                agents.

        Raises:
            AuthenticationError: If API key is invalid or missing.
            ConfigurationError: If required configuration is missing.
            OrganizationResourceNotFoundError: If organization not found by ID
                or name passed for client configuration
            OrbitResourceNotFoundError: If orbit not found by ID
                or name passed for client configuration
            CollectionResourceNotFoundError: If collection not found
                by ID or name passed for client configuration

        Example:
        ```python
        luml = LumlClient(
            api_key="luml_your_api_key",
            organization="0199c455-21ec-7c74-8efe-41470e29bae5",
            orbit="0199c455-21ed-7aba-9fe5-5231611220de"
        )

        luml = LumlClient(
            api_key="luml_your_api_key",
            organization="My Personal Organization",
            orbit="Default Orbit"
        )
        ```

        Note:
            For long-running operations, consider using the async version:
                AsyncLumlClient.

            Default resource configuration is optional. If no values are provided during
            client initialization and you have only one organization, orbit,
            or collection, the appropriate resource will be automatically set as default

            Hierarchy constraints:

            - Cannot set default orbit without setting default organization first
            - Cannot set default collection without setting default orbit first
            - Default orbit must belong to the default organization
            - Default collection must belong to the default orbit

            You can change default resource after client inizialization
                ``luml.organization="0199c455-21ec-7c74-8efe-41470e29bae5"``.
        """

        LumlClientBase.__init__(self, base_url=base_url, api_key=api_key)
        SyncBaseClient.__init__(self, base_url=self._base_url, max_retries=max_retries)

        try:
            if scope_to_orbit or self._api_key.startswith("work_"):
                if not is_uuid(organization) or not is_uuid(orbit):
                    raise LumlAPIError("Organization and orbit IDs are required")
                if collection is not None and not is_uuid(collection):
                    raise LumlAPIError("Expected a collection ID")
                self._organization = organization
                self._orbit = orbit
                self._collection = collection
                base = self._client.build_request(
                    "GET", f"/v1/organizations/{organization}/orbits/{orbit}"
                ).url

                def check_orbit(request: Request) -> None:
                    path = request.url.path
                    if (
                        request.url.origin != base.origin
                        or not (path == base.path or path.startswith(base.path + "/"))
                        or ".." in path.split("/")
                        or "\\" in path
                    ):
                        raise LumlAPIError("Request outside the assigned orbit")

                self._client.event_hooks["request"].append(check_orbit)
                return

            validated_org = self._validate_organization(organization)
            self._organization = validated_org

            validated_orbit = self._validate_orbit(orbit)
            self._orbit = validated_orbit

            validated_collection = self._validate_collection(collection)
            self._collection = validated_collection
        except BaseException:
            self.close()
            raise

    def _validate_organization(self, org_value: str | None) -> str | None:
        all_organizations = self.organizations.list()
        return self._validate_default_resource(
            org_value, all_organizations, OrganizationResourceNotFoundError
        )

    def _validate_orbit(self, orbit_value: str | None) -> str | None:
        if not orbit_value and not self._organization:
            return None

        all_orbits = self.orbits.list()

        if not self._organization and orbit_value:
            raise ConfigurationError(
                "Orbit",
                "Default organization must be set before setting default orbit.",
                all_values=all_orbits,
            )
        return self._validate_default_resource(
            orbit_value, all_orbits, OrbitResourceNotFoundError
        )

    def _validate_collection_by_name(self, collection_value: str) -> str | None:
        collections_result = self.collections.list(search=collection_value)
        if len(collections_result.items) == 1:
            collection = collections_result.items[0]
            return collection.id if collection.name == collection_value else None
        if len(collections_result.items) > 1:
            exact_matches = [
                collection
                for collection in self.collections.list_all(search=collection_value)
                if collection.name == collection_value
            ]
            if len(exact_matches) == 1:
                return exact_matches[0].id
            if len(exact_matches) > 1:
                raise CollectionResourceNotFoundError(
                    f"'{collection_value}' "
                    f"(multiple collections with this name found, use collection ID)",
                    all_values=exact_matches,
                    has_more=False,
                )
        return None

    def _validate_collection(self, collection_value: str | None) -> str | None:
        if not collection_value and (not self._organization or not self._orbit):
            return None

        if (not self._organization or not self._orbit) and collection_value:
            collections_result = self.collections.list()
            raise ConfigurationError(
                "Collection",
                "Default organization and orbit must be "
                "set before setting default collection.",
                all_values=collections_result.items,
                has_more=collections_result.cursor is not None,
            )

        if not collection_value:
            collections_result = self.collections.list(limit=2)
            if len(collections_result.items) == 0:
                return None
            if len(collections_result.items) == 1 and collections_result.cursor is None:
                return collections_result.items[0].id
            return None

        if is_uuid(collection_value):
            for collection in self.collections.list_all():
                if collection.id == collection_value:
                    return collection.id
        else:
            return self._validate_collection_by_name(collection_value)

        collections_result = self.collections.list()
        raise CollectionResourceNotFoundError(
            collection_value,
            all_values=collections_result.items,
            has_more=collections_result.cursor is not None,
        )

    @cached_property
    def organizations(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "OrganizationResource":
        """Organizations interface."""
        from luml_api.resources.organizations import OrganizationResource

        return OrganizationResource(self)

    @cached_property
    def bucket_secrets(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "BucketSecretResource":
        """Bucket Secrets interface."""
        from luml_api.resources.bucket_secrets import BucketSecretResource

        return BucketSecretResource(self)

    @cached_property
    def orbits(self) -> "OrbitResource":  # ty: ignore[incompatible-mutable-override]
        """Orbits interface."""
        from luml_api.resources.orbits import OrbitResource

        return OrbitResource(self)

    @cached_property
    def collections(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "CollectionResource":
        """Collections interface."""
        from luml_api.resources.collections import CollectionResource

        return CollectionResource(self)

    @cached_property
    def artifacts(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "ArtifactResource":
        """Artifacts interface."""
        from luml_api.resources.artifacts import ArtifactResource

        return ArtifactResource(self)

    @cached_property
    def tracks(self) -> "TrackResource":  # ty: ignore[incompatible-mutable-override]
        """Tracks interface."""
        from luml_api.resources.tracks import TrackResource

        return TrackResource(self)

    @cached_property
    def skills(self) -> "SkillResource":  # ty: ignore[incompatible-mutable-override]
        """Skills of the organization and of its agents."""
        from luml_api.resources.skills import SkillResource

        return SkillResource(self)

    @cached_property
    def agent_secrets(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "AgentSecretResource":
        """Secrets of the organization for agents, and agents' own secrets."""
        from luml_api.resources.agent_secrets import AgentSecretResource

        return AgentSecretResource(self)

    @cached_property
    def deployments(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "DeploymentResource":
        """Deployments and their monitoring."""
        from luml_api.resources.deployments import DeploymentResource

        return DeploymentResource(self)

    @cached_property
    def satellites(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "SatelliteResource":
        """Satellites and their advertised operations."""
        from luml_api.resources.satellites import SatelliteResource

        return SatelliteResource(self)

    @cached_property
    def live_sessions(  # ty: ignore[incompatible-mutable-override]
        self,
    ) -> "LiveSessionResource":
        """Live sessions exposed through a relay."""
        from luml_api.resources.live_sessions import LiveSessionResource

        return LiveSessionResource(self)

    @cached_property
    def flows(self) -> "FlowResource":  # ty: ignore[incompatible-mutable-override]
        """Flows on the orbit's Flow page, each served through a live session."""
        from luml_api.resources.flows import FlowResource

        return FlowResource(self)

    @cached_property
    def relays(self) -> "RelayResource":  # ty: ignore[incompatible-mutable-override]
        """Relays that serve live sessions."""
        from luml_api.resources.relays import RelayResource

        return RelayResource(self)
