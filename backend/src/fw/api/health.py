from functools import lru_cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.config import Settings, get_settings
from fw.core.db import get_db

router = APIRouter(tags=["Health"])


@lru_cache
def app_version() -> str:
    """The release this API runs (the version hook keeps backend/pyproject.toml in step)."""
    try:
        return package_version("field-worker-tracker-backend")
    except PackageNotFoundError:
        return "unknown"


class HealthResponse(BaseModel):
    status: str
    country: str
    environment: str
    version: str = ""


class ReadinessResponse(BaseModel):
    status: str
    database: str


@router.api_route(
    "/health",
    methods=["GET"],
    response_model=HealthResponse,
    summary="Liveness check",
)
@router.api_route("/health", methods=["HEAD"], include_in_schema=False)
@router.api_route(
    "/health/liveness",
    methods=["GET"],
    response_model=HealthResponse,
    summary="Liveness check alias",
)
@router.api_route("/health/liveness", methods=["HEAD"], include_in_schema=False)
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        country=settings.DEPLOYMENT_COUNTRY,
        environment=settings.APP_ENV,
        version=app_version(),
    )


@router.api_route(
    "/health/ready",
    methods=["GET"],
    response_model=ReadinessResponse,
    responses={503: {"description": "Service not ready"}},
    summary="Readiness check",
)
# HEAD is served but kept out of the schema: a route with two methods gets an operationId
# from a set, which changes between runs and broke the "API schema unchanged" CI check.
@router.api_route("/health/ready", methods=["HEAD"], include_in_schema=False)
@router.api_route(
    "/health/readiness",
    methods=["GET"],
    response_model=ReadinessResponse,
    responses={503: {"description": "Service not ready"}},
    summary="Readiness check alias",
)
# HEAD is served but kept out of the schema: a route with two methods gets an operationId
# from a set, which changes between runs and broke the "API schema unchanged" CI check.
@router.api_route("/health/readiness", methods=["HEAD"], include_in_schema=False)
async def health_ready(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    try:
        await db.execute(text("SELECT 1;"))
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "ready", "database": "connected"},
        )
    except Exception as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not_ready",
                "database": "disconnected",
                "detail": str(exc),
            },
        )
