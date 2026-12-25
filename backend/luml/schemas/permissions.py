from enum import StrEnum

from pydantic import BaseModel

from luml.schemas.base import BaseOrmConfig
from luml.schemas.orbit import OrbitRole
from luml.schemas.organization import OrgRole


class Resource(StrEnum):
    ORGANIZATION = "organization"
    ORGANIZATION_USER = "organization_user"
    ORGANIZATION_INVITE = "organization_invite"
    ORBIT = "orbit"
    ORBIT_USER = "orbit_user"
    BILLING = "billing"
    BUCKET_SECRET = "bucket_secret"
    ARTIFACT = "artifact"
    COLLECTION = "collection"
    SATELLITE = "satellite"
    ORBIT_SECRET = "orbit_secret"
    DEPLOYMENT = "deployment"
    TRACK = "track"
    LIVE_SESSION = "live_session"
    RELAY = "relay"
    AGENT = "agent"
    SKILL = "skill"
    AGENT_SECRET = "agent_secret"


class Action(StrEnum):
    READ = "read"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    LIST = "list"
    LEAVE = "leave"
    DEPLOY = "deploy"
    ACCEPT = "accept"
    REJECT = "reject"


class OrgPermission(BaseModel, BaseOrmConfig):
    role: OrgRole | str
    resource: Resource
    action: Action


class OrbitPermission(BaseModel, BaseOrmConfig):
    role: OrbitRole | str
    resource: Resource
    action: Action


organization_permissions = {
    OrgRole.OWNER: {
        Resource.AGENT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORGANIZATION: [Action.READ, Action.UPDATE, Action.DELETE],
        Resource.ORGANIZATION_USER: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORGANIZATION_INVITE: [
            Action.CREATE,
            Action.DELETE,
            Action.LIST,
            # Action.ACCEPT,
            # Action.REJECT,
            Action.READ,
        ],
        Resource.ORBIT: [
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.LIST,
            Action.READ,
        ],
        Resource.ORBIT_USER: [
            Action.LIST,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.READ,
        ],
        Resource.SATELLITE: [
            Action.CREATE,
            Action.LIST,
            Action.READ,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.DEPLOYMENT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORBIT_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.BUCKET_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ARTIFACT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.DEPLOY,
        ],
        Resource.COLLECTION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.DEPLOY,
        ],
        Resource.TRACK: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.LIVE_SESSION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.RELAY: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.SKILL: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.AGENT_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.BILLING: [Action.READ, Action.UPDATE],
    },
    OrgRole.ADMIN: {
        Resource.AGENT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORGANIZATION: [Action.READ, Action.UPDATE, Action.LEAVE],
        Resource.ORGANIZATION_USER: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORGANIZATION_INVITE: [
            Action.CREATE,
            Action.DELETE,
            Action.LIST,
            # Action.ACCEPT,
            # Action.REJECT,
            Action.READ,
        ],
        Resource.ORBIT: [Action.CREATE, Action.UPDATE, Action.LIST, Action.READ],
        Resource.ORBIT_USER: [
            Action.LIST,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.READ,
        ],
        Resource.SATELLITE: [
            Action.CREATE,
            Action.LIST,
            Action.READ,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.DEPLOYMENT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORBIT_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.BUCKET_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.COLLECTION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.DEPLOY,
        ],
        Resource.ARTIFACT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.DEPLOY,
        ],
        Resource.TRACK: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.LIVE_SESSION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.RELAY: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.SKILL: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.AGENT_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
    },
    OrgRole.MEMBER: {
        Resource.AGENT: [Action.LIST, Action.READ],
        Resource.ORGANIZATION: [Action.LEAVE],
        Resource.ORBIT: [Action.LIST],
        Resource.RELAY: [Action.LIST, Action.READ],
    },
}

orbit_permissions = {
    OrbitRole.ADMIN: {
        Resource.ORBIT: [
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.LIST,
            Action.READ,
        ],
        Resource.ORBIT_USER: [
            Action.LIST,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.READ,
        ],
        Resource.ARTIFACT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
            Action.DEPLOY,
        ],
        Resource.COLLECTION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.TRACK: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.LIVE_SESSION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.SATELLITE: [
            Action.CREATE,
            Action.LIST,
            Action.READ,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.DEPLOYMENT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.ORBIT_SECRET: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
    },
    OrbitRole.MEMBER: {
        Resource.ORBIT: [Action.LIST, Action.READ],
        Resource.ARTIFACT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
        ],
        Resource.COLLECTION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
        ],
        Resource.TRACK: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
        ],
        Resource.LIVE_SESSION: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        ],
        Resource.DEPLOYMENT: [
            Action.LIST,
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
        ],
        Resource.SATELLITE: [Action.CREATE, Action.LIST, Action.READ],
        Resource.ORBIT_SECRET: [Action.LIST, Action.CREATE],
    },
}
