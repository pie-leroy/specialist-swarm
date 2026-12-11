"""FastAPI app: static single-page UI + a tiny JSON/SSE API around RunManager.

Local use only: bind to 127.0.0.1, reject foreign Host headers (DNS rebinding)
and require JSON bodies on POST (blocks cross-site form posts).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from santa import settings
from santa.web.runner import RunManager

STATIC_DIR = Path(__file__).parent / "static"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
MAX_ANSWER_CHARS = 2000


def _host_name(header: str | None) -> str:
    """Host header without its port, IPv6 literals kept in brackets."""
    value = header or ""
    return value.split("]")[0] + "]" if value.startswith("[") else value.split(":")[0]


class Answer(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)


def create_app(manager: RunManager, config: settings.RunConfig, demo: bool = False) -> FastAPI:
    app = FastAPI(title="Atelier du Père Noël", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if _host_name(request.headers.get("host")) not in ALLOWED_HOSTS:
            return JSONResponse({"detail": "host not allowed"}, status_code=403)
        if request.method == "POST" and request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "JSON body required"}, status_code=415)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        return response

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/api/config")
    def get_config() -> dict:
        data = config.to_dict()
        data["demo"] = demo
        return data

    @app.get("/api/state")
    def get_state() -> dict:
        return manager.status()

    @app.post("/api/start")
    def start() -> dict:
        if not manager.start():
            raise HTTPException(409, "Une conversation est déjà en cours")
        return {"ok": True}

    @app.post("/api/answer")
    def answer(body: Answer) -> dict:
        if not manager.answer(body.text.strip()):
            raise HTTPException(409, "Aucune conversation en cours")
        return {"ok": True}

    @app.post("/api/stop")
    def stop() -> dict:
        return {"ok": manager.stop()}

    @app.get("/api/events")
    def events(request: Request, after: int = 0) -> StreamingResponse:
        last_id = request.headers.get("last-event-id")
        cursor = int(last_id) + 1 if last_id and last_id.isdigit() else after

        def sse() -> Iterator[str]:
            yield "retry: 2000\n\n"
            for item in manager.stream(cursor):
                if item is None:
                    yield ": keepalive\n\n"
                else:
                    index, event = item
                    yield f"id: {index}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            sse(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        )

    return app
