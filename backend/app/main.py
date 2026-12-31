import logging

from fastapi import Depends, FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.modules.audit.router import audit_router
from app.modules.auth.router import auth_router, users_router
from app.modules.customers.router import customers_router
from app.modules.fleet.router import drivers_router, vehicles_router
from app.modules.shipments.router import exceptions_router, shipments_router

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
    )
    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(drivers_router)
    application.include_router(vehicles_router)
    application.include_router(customers_router)
    application.include_router(shipments_router)
    application.include_router(exceptions_router)
    application.include_router(audit_router)

    @application.exception_handler(SQLAlchemyError)
    def handle_sqlalchemy_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.exception("Unhandled database error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    @application.get("/health", tags=["health"])
    def health_check(db: Session = Depends(get_db)) -> JSONResponse:
        """Verify application and PostgreSQL database connectivity."""
        try:
            db.execute(text("SELECT 1"))
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"status": "healthy", "database": "connected"},
            )
        except SQLAlchemyError:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "unhealthy", "database": "unavailable"},
            )

    return application


app = create_app()
