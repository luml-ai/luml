import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.authentication import AuthenticationMiddleware

from luml.api.agents import agent_work_router, agent_worker_router, gateway_router
from luml.api.auth import api_key_validate_router, auth_router
from luml.api.bucket_secret_urls import bucket_secret_urls_router
from luml.api.organization.organization import organization_router
from luml.api.organization_routes import organization_all_routers
from luml.api.platform_admin import (
    PLATFORM_ADMIN_PREFIX,
    platform_admin_config,
    platform_admin_routers,
)
from luml.api.relays import relay_worker_router
from luml.api.satellites import satellite_contract_router, satellite_worker_router
from luml.api.user_routes import users_routers
from luml.handlers.platform_admin import (
    PLATFORM_ADMIN_LOGGER,
    configure_platform_admin_logging,
)
from luml.infra.error_handlers import request_validation_error_handler
from luml.infra.exceptions import ApplicationError
from luml.infra.middleware import (
    CookieCSRFMiddleware,
    CrossOriginBlockMiddleware,
    DatabaseErrorMiddleware,
    RequestBodyLimitMiddleware,
    SecurityHeadersMiddleware,
)
from luml.infra.rate_limits import (
    RateLimitHeadersMiddleware,
    SenderRateLimitMiddleware,
)
from luml.infra.security import JWTAuthenticationBackend
from luml.settings import config

platform_admin_logger = logging.getLogger(PLATFORM_ADMIN_LOGGER)


class AppService(FastAPI):
    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("strict_content_type", False)
        super().__init__(*args, **kwargs)

        self.include_router(router=auth_router, prefix="/v1")
        self.include_router(router=users_routers, prefix="/v1")
        self.include_router(router=organization_router, prefix="/v1")
        self.include_router(router=organization_all_routers, prefix="/v1")
        self.include_router(router=api_key_validate_router, prefix="/v1")
        self.include_router(router=agent_worker_router)
        self.include_router(router=agent_work_router)
        self.include_router(router=gateway_router)
        self.include_router(router=satellite_contract_router)
        self.include_router(router=satellite_worker_router)
        self.include_router(router=relay_worker_router)
        self.include_router(router=bucket_secret_urls_router, prefix="/v1")
        if platform_admin_config.enabled:
            self.include_router(router=platform_admin_routers, prefix="/v1")
        self.add_middleware(SenderRateLimitMiddleware)
        self.include_authentication()
        self.add_middleware(DatabaseErrorMiddleware)
        self.add_middleware(
            RequestBodyLimitMiddleware, max_bytes=config.MAX_REQUEST_BODY_BYTES
        )
        self.include_error_handlers()
        self.openapi()

        self.add_middleware(SecurityHeadersMiddleware)
        self.add_middleware(RateLimitHeadersMiddleware)

        allowed_origins = [origin.strip() for origin in config.CORS_ORIGINS.split(",")]
        self.add_middleware(CookieCSRFMiddleware, allowed_origins=allowed_origins)
        self.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=[
                "Retry-After",
                "X-RateLimit-Limit",
                "X-RateLimit-Remaining",
                "X-RateLimit-Reset",
            ],
        )

        if platform_admin_config.enabled:
            self.enable_platform_admin()

    def enable_platform_admin(self) -> None:
        self.add_middleware(
            CrossOriginBlockMiddleware, path_prefix=f"/v1{PLATFORM_ADMIN_PREFIX}"
        )
        configure_platform_admin_logging()
        platform_admin_logger.info(
            "Platform admin enabled for %s via %s",
            platform_admin_config.admin_email,
            ", ".join(sorted(platform_admin_config.auth_methods)),
        )

    def include_authentication(self) -> None:
        self.add_middleware(
            AuthenticationMiddleware,
            backend=JWTAuthenticationBackend(),
        )

    def include_error_handlers(self) -> None:
        @self.exception_handler(ApplicationError)
        async def service_error_handler(
            request: Request,
            exc: ApplicationError,
        ) -> JSONResponse:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.message},
            )

        @self.exception_handler(RequestValidationError)
        async def validation_error_handler(
            request: Request,
            exc: RequestValidationError,
        ) -> JSONResponse:
            return await request_validation_error_handler(request, exc)

    def openapi(self) -> dict[str, Any]:
        openapi_schema = super().openapi()
        openapi_schema["info"].update(
            title="LUML AI API",
            version="1.0.0",
            description="API docs for LUML AI",
        )
        openapi_schema["components"]["securitySchemes"] = {
            "BearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
        }
        openapi_schema["security"] = [{"BearerAuth": []}]
        self.openapi_schema = openapi_schema
        return self.openapi_schema
