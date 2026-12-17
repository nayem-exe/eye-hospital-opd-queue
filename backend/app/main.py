"""FastAPI application entrypoint for Hospital Appointment & OPD Queue System."""

from contextlib import asynccontextmanager
import logging
from typing import AsyncIterator

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mysql.connector import Error as MySQLError

from app.config import get_settings
from app.db import check_db_health, close_db_pool, init_db_pool
from app.exceptions import DomainError
from app.routers import appointments, doctors, queue
from app.schemas import HealthResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize MySQL connection pool at startup and release on shutdown."""
    try:
        init_db_pool()
    except MySQLError as exc:
        logger.warning("Database pool initialization deferred (MySQL unreachable): %s", exc)
    yield
    close_db_pool()


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Production-style Hospital Appointment & OPD Queue Management API "
        "built with FastAPI, Pydantic v2, and raw parameterized MySQL 8.x transactions."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message},
    )


@app.exception_handler(MySQLError)
async def mysql_error_handler(_: Request, exc: MySQLError) -> JSONResponse:
    logger.exception("Unhandled MySQL error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "A database error occurred while processing the request."},
    )


@app.get("/api/health", response_model=HealthResponse, tags=["Health"])
def healthcheck() -> HealthResponse:
    """Verify API and MySQL pool health."""
    db_ok = check_db_health()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database="connected" if db_ok else "unreachable",
        app_name=settings.app_name,
    )


app.include_router(doctors.router)
app.include_router(appointments.router)
app.include_router(queue.router)
