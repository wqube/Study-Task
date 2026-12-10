from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from b1_api.routes import router as api_router
from b2_lti.routes import router as lti_router
from b2_lti.session import demo_enabled
from studytask.db import default_db_url, session_factory
from studytask.errors import DomainError
from studytask.sqlite_schema import prepare_sqlite

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def create_app(database_url=None):
    url = database_url or default_db_url()
    factory = session_factory(url)

    @asynccontextmanager
    async def lifespan(app):
        if url.startswith("sqlite"):
            prepare_sqlite(factory.kw["bind"])
        yield
        factory.kw["bind"].dispose()

    app = FastAPI(title="StudyTask", version="1.0", lifespan=lifespan)
    app.state.db_factory = factory

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, error: DomainError):
        return JSONResponse(status_code=error.status_code, content=jsonable_encoder({
            "error": {
                "code": error.code, "message": error.message, "details": error.details,
                "requestId": str(uuid4()),
            },
        }))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return await domain_error(request, DomainError(
            422, "VALIDATION_ERROR", "Проверьте заполнение полей.",
            [{"path": item["loc"], "message": item["msg"]} for item in error.errors()],
        ))

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith(("/api/", "/lti/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(api_router)
    app.include_router(lti_router)
    from b3_moodle.admin import router as admin_router

    app.include_router(admin_router)
    if demo_enabled():
        from b2_lti.demo import router as demo_router

        app.include_router(demo_router)
    app.mount("/", StaticFiles(directory=FRONTEND, html=True, check_dir=False), name="spa")
    return app


app = create_app()
