import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from paycare.api import demo, export, gst, invoices, system, workspace
from paycare.config import get_settings

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"  # built SPA (Docker image)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(start_worker: bool | None = None) -> FastAPI:
    run_worker = get_settings().worker_enabled if start_worker is None else start_worker

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        worker = None
        if run_worker:
            from paycare.db.session import session_factory
            from paycare.workflow.worker import Worker

            worker = Worker(session_factory())
            worker.start()
        yield
        if worker:
            await worker.stop()

    app = FastAPI(title="PayCare API", version="0.5.0", lifespan=lifespan)
    for r in (system.router, invoices.router, workspace.router, demo.router, gst.router, export.router):
        app.include_router(r)

    if STATIC_DIR.exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            candidate = STATIC_DIR / path
            if path and not path.startswith("api/") and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
