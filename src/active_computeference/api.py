"""Loopback API sharing the Python operation registry and durable store."""

from contextlib import asynccontextmanager
from email.message import Message
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import __version__
from .json_codec import loads
from .operations import REGISTRY, Client


def _json_body_route(scope):
    """Match only JSON operation submissions, preserving framework media rules."""
    if scope["method"] != "POST":
        return False
    path = scope.get("path", "")
    root_path = scope.get("root_path", "")
    if root_path and path.startswith(root_path):
        remainder = path[len(root_path):]
        if not remainder or remainder.startswith("/"):
            path = remainder or "/"
    prefix = "/v1/operations/"
    operation = path[len(prefix):] if path.startswith(prefix) else ""
    if path != "/v1/runs" and (not operation or "/" in operation):
        return False
    content_type = Headers(scope=scope).get("content-type")
    if not content_type:
        # This preflight cannot enable a body the framework's own content-type
        # gate refuses. It also protects versions that parse headerless JSON.
        return True
    message = Message()
    message["content-type"] = content_type
    subtype = message.get_content_subtype()
    return message.get_content_maintype() == "application" and (
        subtype == "json" or subtype.endswith("+json")
    )


class RequestLimit:
    """Bound JSON admission before framework parsing, including chunked bodies."""

    def __init__(self, app, maximum=4 * 1024 * 1024):
        self.app, self.maximum = app, maximum

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.maximum:
                return await JSONResponse({"detail": "request exceeds4MiB"}, status_code=413)(
                    scope, receive, send
                )
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        body = bytes(body)
        if body and _json_body_route(scope):
            try:
                loads(body)
            except (ValueError, TypeError):
                # Do not reflect decoder input, duplicate key names, or values.
                return await JSONResponse(
                    {
                        "detail": {
                            "message": "request validation failed",
                            "details": [
                                {
                                    "type": "json_invalid",
                                    "loc": ["body"],
                                    "msg": "body must contain unambiguous finite UTF-8 JSON",
                                }
                            ],
                        }
                    },
                    status_code=422,
                )(scope, receive, send)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


class Submit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: str
    parameters: dict = Field(default_factory=dict)


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    parameters: dict = Field(default_factory=dict)


def _validation_detail(error):
    """Retain field/error identities without reflecting request values or contexts."""
    if isinstance(error, (ValidationError, RequestValidationError)):
        return {
            "message": "request validation failed",
            "details": [
                {key: value for key, value in entry.items() if key in ("type", "loc", "msg")}
                for entry in error.errors()
            ],
        }
    return str(error)


def create_app(state: Path | str | None = None) -> FastAPI:
    client = Client(state)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await run_in_threadpool(client.close)

    app = FastAPI(title="Active_Computeference", version=__version__, lifespan=lifespan)
    app.add_middleware(RequestLimit)
    app.state.client = client

    @app.exception_handler(RequestValidationError)
    async def invalid_envelope(request: Request, error: RequestValidationError):
        return JSONResponse({"detail": _validation_detail(error)}, status_code=422)

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        from urllib.parse import urlsplit

        try:
            host = urlsplit("http://" + request.headers.get("host", "")).hostname
        except ValueError:
            host = None
        origin = request.headers.get("origin")
        if host not in ("localhost", "127.0.0.1", "::1", "testserver"):
            return JSONResponse({"detail": "loopback host required"}, status_code=403)
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "same-origin requests required"}, status_code=403)
        return await call_next(request)

    @app.get("/v1/operations")
    def operations():
        return {
            name: {
                "empirical": spec.empirical,
                "parameters": spec.arguments.model_json_schema(),
                "execution_seconds": spec.execution_seconds if spec.execution_seconds is not None else 1800,
            }
            for name, spec in REGISTRY.items()
        }

    @app.post("/v1/operations/{operation}")
    def invoke(operation: str, request: Call):
        try:
            return client.call(operation, request.parameters)
        except (ValueError, KeyError) as error:
            raise HTTPException(422, _validation_detail(error)) from error

    @app.post("/v1/runs", status_code=202)
    def submit(request: Submit):
        try:
            return client.submit(request.operation, request.parameters)
        except ValueError as error:
            raise HTTPException(422, _validation_detail(error)) from error

    @app.get("/v1/runs/{run_id}")
    def inspect(run_id: str):
        try:
            return client.inspect(run_id)
        except KeyError as error:
            raise HTTPException(404, "unknown run") from error

    @app.post("/v1/runs/{run_id}/cancel")
    def cancel(run_id: str):
        try:
            return client.cancel(run_id)
        except KeyError as error:
            raise HTTPException(404, "unknown run") from error

    @app.get("/v1/artifacts/{artifact_id}")
    def artifact(artifact_id: str):
        try:
            return client.store.artifact(artifact_id)
        except (ValueError, FileNotFoundError) as error:
            raise HTTPException(404, str(error)) from error

    return app
