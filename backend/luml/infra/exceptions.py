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


class AuthError(ApplicationError):
    def __init__(
        self,
        message: str = "Authentication error",
        status_code: int = status.HTTP_401_UNAUTHORIZED,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
        )


class RefreshTokenReusedError(AuthError):
    def __init__(self) -> None:
        super().__init__("Token has been revoked", status.HTTP_400_BAD_REQUEST)


class AccountDeleteError(ApplicationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class NotFoundError(ApplicationError):
    def __init__(self, message: str = "Not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class OrganizationLimitReachedError(ApplicationError):
    def __init__(self, message: str = "Organization reached users limit") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrganizationDeleteError(ApplicationError):
    def __init__(self, message: str = "Organization cant be deleted") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrganizationMemberAlreadyExistsError(ApplicationError):
    def __init__(self, message: str = "Organization member already exists") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrganizationMemberNotFoundError(ApplicationError):
    def __init__(self, message: str = "Organization member not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class OrganizationInviteNotFoundError(ApplicationError):
    def __init__(self, message: str = "Organization invite not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class OrganizationInviteExpiredError(ApplicationError):
    def __init__(
        self,
        message: str = (
            "This invitation has expired. "
            "Ask an organization owner or admin to send a new one."
        ),
    ) -> None:
        super().__init__(message, status.HTTP_410_GONE)


class OrganizationInviteAlreadyExistsError(ApplicationError):
    def __init__(self, message: str = "Organization invite already exists") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class EmailDeliveryError(ApplicationError):
    def __init__(
        self,
        message: str = "Error sending email",
        status_code: int = status.HTTP_503_SERVICE_UNAVAILABLE,
    ) -> None:
        super().__init__(message, status_code)


class CollectionDeleteError(ApplicationError):
    def __init__(self, message: str = "Collection cant be deleted") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrbitLimitReachedError(ApplicationError):
    def __init__(self, message: str = "Orbit reached users limit") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class GoogleCodeMissingError(ApplicationError):
    def __init__(self, message: str = "Google code is missing") -> None:
        super().__init__(message, status.HTTP_400_BAD_REQUEST)


class InsufficientPermissionsError(ApplicationError):
    def __init__(self, message: str = "Not enough rights") -> None:
        super().__init__(message, status.HTTP_403_FORBIDDEN)


class BucketSecretInUseError(ApplicationError):
    def __init__(
        self,
        message: str = "Cannot delete a bucket used by an orbit, an agent or skills",
    ) -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrbitSecretInUseError(ApplicationError):
    def __init__(self, deployment_names: list[str]) -> None:
        self.deployment_names = deployment_names
        super().__init__(
            "Cannot delete secret that is used by deployments: "
            + ", ".join(deployment_names),
            status.HTTP_409_CONFLICT,
        )


class UserAPIKeyCreateError(ApplicationError):
    def __init__(self, message: str = "Error creating api key for user") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class APIKeyNotFoundError(ApplicationError):
    def __init__(self, message: str = "API key not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class OrbitError(ApplicationError):
    def __init__(
        self, message: str = "Orbit Error", status_code: int = status.HTTP_409_CONFLICT
    ) -> None:
        super().__init__(message, status_code)


class OrbitMemberNotAllowedError(ApplicationError):
    def __init__(self, message: str = "User cannot be added to orbit") -> None:
        super().__init__(message, status.HTTP_400_BAD_REQUEST)


class OrbitMemberAlreadyExistsError(ApplicationError):
    def __init__(
        self, message: str = "Member for this this user already exist."
    ) -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrbitAccessDeniedError(ApplicationError):
    def __init__(self, message: str = "Access to orbit denied") -> None:
        super().__init__(message, status.HTTP_403_FORBIDDEN)


class OrbitMemberNotFoundError(ApplicationError):
    def __init__(self, message: str = "Orbit member not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class OrbitLevelAgentMembershipError(ApplicationError):
    def __init__(
        self,
        message: str = (
            "An orbit-level agent stays in its own orbit: it cannot be added "
            "to another orbit or removed from its own"
        ),
    ) -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class OrbitNotFoundError(ApplicationError):
    def __init__(self, message: str = "Orbit not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class InvalidStatusTransitionError(ApplicationError):
    def __init__(self, message: str = "Invalid status transition") -> None:
        super().__init__(message, status.HTTP_400_BAD_REQUEST)


class RepositoryError(Exception):
    def __init__(
        self,
        message: str = "Repository error",
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class DatabaseConstraintError(RepositoryError):
    def __init__(
        self,
        message: str = "Database Constraint Error.",
        status_code: int = status.HTTP_409_CONFLICT,
    ) -> None:
        super().__init__(message, status_code)


class ArtifactStatusMismatchError(RepositoryError):
    status: str

    def __init__(self, artifact_status: str) -> None:
        self.status = artifact_status
        super().__init__(
            f"Cannot create deployment for artifact with status '{artifact_status}'.",
            status_code=status.HTTP_409_CONFLICT,
        )


class InvalidSortingError(ApplicationError):
    def __init__(
        self,
        message: str = "Invalid sorting",
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        super().__init__(message, status_code)


class BucketSecretNotFoundError(ApplicationError):
    def __init__(self, message: str = "Bucket secret not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class ChunkNameTakenError(ApplicationError):
    name: str
    confirmed: bool

    def __init__(self, name: str, *, confirmed: bool) -> None:
        self.name = name
        self.confirmed = confirmed
        state = "already confirmed" if confirmed else "requested but not uploaded"
        super().__init__(f"Chunk '{name}' is {state}", status.HTTP_409_CONFLICT)


class CollectionNotFoundError(ApplicationError):
    def __init__(self, message: str = "Collection not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class ArtifactNotFoundError(ApplicationError):
    def __init__(self, message: str = "Artifact not found") -> None:
        super().__init__(message, status.HTTP_404_NOT_FOUND)


class ArtifactInUseError(ApplicationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class ArtifactDeployedError(ArtifactInUseError):
    def __init__(
        self,
        message: str = "Cannot delete artifact because it is used in deployments.",
    ) -> None:
        super().__init__(message)


class ArtifactBeingDeletedError(ApplicationError):
    def __init__(
        self,
        message: str = "Artifact is being deleted and cannot be linked to a track.",
    ) -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class ArtifactTrackedError(ArtifactInUseError):
    def __init__(
        self,
        message: str = (
            "Artifact is referenced by one or more tracks. "
            "Remove it from all tracks before deleting."
        ),
    ) -> None:
        super().__init__(message)


class ArtifactTypeMismatchError(ApplicationError):
    def __init__(
        self,
        message: str = "Artifact type is not allowed for this collection type",
    ) -> None:
        super().__init__(message, status.HTTP_400_BAD_REQUEST)


class InvalidSkillArtifactError(ApplicationError):
    def __init__(self, message: str) -> None:
        super().__init__(
            f"Not a skill artifact: {message}", status.HTTP_400_BAD_REQUEST
        )


class BucketConnectionError(ApplicationError):
    def __init__(
        self,
        message: str = "Failed to connect to bucket.",
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
        )


class LiveSessionEndedError(ApplicationError):
    def __init__(self, message: str = "Live session has ended") -> None:
        super().__init__(message, status.HTTP_409_CONFLICT)


class RelayHasUnendedSessionsError(ApplicationError):
    def __init__(self, action: str, unended_sessions: int) -> None:
        sessions = (
            "1 session that has"
            if unended_sessions == 1
            else f"{unended_sessions} sessions that have"
        )
        super().__init__(
            f"Cannot {action}: the relay has {sessions} not ended",
            status.HTTP_409_CONFLICT,
        )
