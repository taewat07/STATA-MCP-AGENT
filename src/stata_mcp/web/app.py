"""Authenticated HTTP facade over the canonical project-local runtime."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from stata_mcp.mcp.schemas import ToolEnvelope, ToolFailure, failure
from stata_mcp.mcp.tools._runtime import MCPRuntime
from stata_mcp.mcp.tools.artifacts import artifact_read
from stata_mcp.mcp.tools.data import data_inspect
from stata_mcp.mcp.tools.execution import _context, run_control, run_execute, run_prepare
from stata_mcp.mcp.tools.graphs import graph_get
from stata_mcp.mcp.tools.results import results_get
from stata_mcp.runs.artifacts import run_artifact_paths
from stata_mcp.runs.model import TERMINAL_STATUSES, RunRecord
from stata_mcp.runs.store import RunStore

from .auth import TokenAuthority
from .models import DataPreviewRequest, RunCreateRequest, shared_json_schema

MAX_FILE_LIST = 2_000
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'self'",
}


def _record_payload(record: RunRecord) -> dict[str, Any]:
    fields = record.model_dump(mode="json")
    return {
        key: fields[key]
        for key in (
            "run_id",
            "project_id",
            "run_name",
            "stem",
            "status",
            "actor_type",
            "actor_client",
            "intent_snapshot",
            "created_at",
            "started_at",
            "finished_at",
            "parent_run_id",
            "plan_id",
        )
    }


def _envelope_response(envelope: ToolEnvelope, *, success_status: int = 200) -> JSONResponse:
    status = success_status if envelope.ok else 400
    if envelope.error and envelope.error.code in {"RUN_NOT_FOUND", "FILE_NOT_FOUND"}:
        status = 404
    return JSONResponse(envelope.model_dump(mode="json"), status_code=status)


class ApiSecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, authority: TokenAuthority) -> None:
        super().__init__(app)
        self.authority = authority

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        if request.url.path.startswith("/api/"):
            header = request.headers.get("authorization", "")
            scheme, _, candidate = header.partition(" ")
            if (
                scheme.lower() != "bearer"
                or not candidate
                or not self.authority.validate(candidate)
            ):
                response: Response = JSONResponse(
                    {"error": {"code": "UNAUTHORIZED", "message": "Valid bearer token required."}},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        return response


def create_dashboard_app(*, project_path: Path, authority: TokenAuthority) -> Starlette:
    root = project_path.resolve(strict=True)
    runtime = MCPRuntime(process_working_directory=root)

    def store() -> tuple[RunStore, Path]:
        _, artifact_root, _ = _context(runtime, str(root))
        return RunStore(artifact_root), artifact_root

    async def home(_: Request) -> HTMLResponse:
        return HTMLResponse(_DASHBOARD_HTML)

    async def schema(_: Request) -> JSONResponse:
        return JSONResponse(shared_json_schema())

    async def dashboard_script(_: Request) -> Response:
        script = (
            Path(__file__).with_name("static").joinpath("dashboard.js").read_text(encoding="utf-8")
        )
        return Response(script, media_type="text/javascript")

    async def list_runs(_: Request) -> JSONResponse:
        ledger = store()[0]
        return JSONResponse({"runs": [_record_payload(item) for item in ledger.list_runs()]})

    async def create_run(request: Request) -> JSONResponse:
        try:
            body = RunCreateRequest.model_validate(await request.json())
            prepared = run_prepare(
                runtime,
                body.run_name,
                body.dofile_content,
                body.intent,
                body.plan_id,
                body.plan_scope,
                body.managed_analysis,
                body.parent_run_id,
                "dashboard",
                str(root),
                actor_type="human",
            )
            if not prepared.ok or not body.execute or prepared.run is None:
                return _envelope_response(prepared, success_status=201)
            executed = run_execute(
                runtime,
                prepared.run.run_id,
                body.background,
                body.timeout_seconds,
                str(root),
            )
            return _envelope_response(executed, success_status=201)
        except (ValidationError, json.JSONDecodeError):
            return _envelope_response(
                failure("INVALID_ARGUMENT", "Request body failed validation.")
            )
        except ToolFailure as error:
            return _envelope_response(failure(error.code, error.message, details=error.details))

    async def run_detail(request: Request) -> JSONResponse:
        ledger, _ = store()
        try:
            record = ledger.get(UUID(request.path_params["run_id"]))
        except ValueError:
            record = None
        if record is None:
            return JSONResponse({"error": {"code": "RUN_NOT_FOUND"}}, status_code=404)
        return JSONResponse({"run": _record_payload(record)})

    async def run_files(request: Request) -> JSONResponse:
        ledger, artifact_root = store()
        try:
            record = ledger.get(UUID(request.path_params["run_id"]))
        except ValueError:
            record = None
        if record is None:
            return JSONResponse({"error": {"code": "RUN_NOT_FOUND"}}, status_code=404)
        run_root = run_artifact_paths(artifact_root, record).run_directory.resolve(strict=True)
        files = []
        for path in sorted(run_root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                files.append(
                    {
                        "relative_path": path.relative_to(run_root).as_posix(),
                        "size": path.stat().st_size,
                    }
                )
                if len(files) == MAX_FILE_LIST:
                    break
        return JSONResponse({"files": files, "truncated": len(files) == MAX_FILE_LIST})

    async def run_file(request: Request) -> JSONResponse:
        try:
            envelope = artifact_read(
                runtime,
                request.path_params["run_id"],
                request.path_params["relative_path"],
                1_048_576,
                str(root),
            )
        except (ToolFailure, ValueError) as error:
            envelope = failure(
                getattr(error, "code", "INVALID_ARGUMENT"),
                getattr(error, "message", "Invalid run or file path."),
            )
        return _envelope_response(envelope)

    async def stream_log(request: Request) -> StreamingResponse:
        run_id = request.path_params["run_id"]
        follow = request.query_params.get("follow") == "true"

        async def chunks() -> Any:
            offset = 0
            while True:
                ledger, artifact_root = store()
                try:
                    record = ledger.get(UUID(run_id))
                except ValueError:
                    record = None
                if record is None:
                    yield 'event: error\ndata: {"code":"RUN_NOT_FOUND"}\n\n'
                    return
                path = run_artifact_paths(artifact_root, record).log
                if path.is_file():
                    size = path.stat().st_size
                    if size > offset:
                        with path.open("rb") as handle:
                            handle.seek(offset)
                            content = handle.read(min(size - offset, 262_144))
                        offset += len(content)
                        payload = json.dumps(
                            {"offset": offset, "content": content.decode("utf-8", "replace")}
                        )
                        yield f"event: log\ndata: {payload}\n\n"
                if (
                    not follow
                    or record.status in TERMINAL_STATUSES
                    or await request.is_disconnected()
                ):
                    yield f"event: status\ndata: {json.dumps({'status': record.status.value})}\n\n"
                    return
                await asyncio.sleep(0.25)

        return StreamingResponse(chunks(), media_type="text/event-stream")

    async def cancel(request: Request) -> JSONResponse:
        try:
            envelope = run_control(runtime, request.path_params["run_id"], "cancel", str(root))
        except (ToolFailure, ValueError) as error:
            envelope = failure(getattr(error, "code", "INVALID_ARGUMENT"), str(error))
        return _envelope_response(envelope)

    async def get_results(request: Request) -> JSONResponse:
        try:
            envelope = results_get(runtime, request.path_params["run_id"], str(root))
        except (ToolFailure, ValueError) as error:
            envelope = failure(getattr(error, "code", "INVALID_ARGUMENT"), str(error))
        return _envelope_response(envelope)

    async def get_graphs(request: Request) -> JSONResponse:
        try:
            envelope = graph_get(
                runtime,
                request.path_params["run_id"],
                request.query_params.get("path"),
                5_000_000,
                str(root),
            )
        except (ToolFailure, ValueError) as error:
            envelope = failure(getattr(error, "code", "INVALID_ARGUMENT"), str(error))
        return _envelope_response(envelope)

    async def preview(request: Request) -> JSONResponse:
        try:
            body = DataPreviewRequest.model_validate(await request.json())
            envelope = data_inspect(
                runtime, body.data_path, body.variables, body.preview_rows, str(root)
            )
        except (ValidationError, json.JSONDecodeError):
            envelope = failure("INVALID_ARGUMENT", "Request body failed validation.")
        except ToolFailure as error:
            envelope = failure(error.code, error.message, details=error.details)
        return _envelope_response(envelope)

    async def compare(request: Request) -> JSONResponse:
        ledger, _ = store()
        try:
            left = ledger.get(UUID(request.query_params["left"]))
            right = ledger.get(UUID(request.query_params["right"]))
        except (KeyError, ValueError):
            left = right = None
        if left is None or right is None:
            return JSONResponse({"error": {"code": "RUN_NOT_FOUND"}}, status_code=404)
        left_payload, right_payload = _record_payload(left), _record_payload(right)
        changed = [key for key in left_payload if left_payload[key] != right_payload[key]]
        return JSONResponse(
            {"left": left_payload, "right": right_payload, "changed_fields": changed}
        )

    app = Starlette(
        routes=[
            Route("/", home),
            Route("/dashboard.js", dashboard_script),
            Route("/api/schema", schema),
            Route("/api/runs", list_runs, methods=["GET"]),
            Route("/api/runs", create_run, methods=["POST"]),
            Route("/api/runs/compare", compare),
            Route("/api/runs/{run_id}", run_detail),
            Route("/api/runs/{run_id}/files", run_files),
            Route("/api/runs/{run_id}/files/{relative_path:path}", run_file),
            Route("/api/runs/{run_id}/log", stream_log),
            Route("/api/runs/{run_id}/cancel", cancel, methods=["POST"]),
            Route("/api/runs/{run_id}/results", get_results),
            Route("/api/runs/{run_id}/graphs", get_graphs),
            Route("/api/data/preview", preview, methods=["POST"]),
        ]
    )
    app.add_middleware(ApiSecurityMiddleware, authority=authority)
    return app


_DASHBOARD_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>STATA-MCP Runs</title><style>
body{font:15px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#17202a}
input,button,textarea{font:inherit;padding:.55rem} textarea{width:100%;min-height:8rem} table{width:100%;border-collapse:collapse}
td,th{padding:.6rem;border-bottom:1px solid #ddd;text-align:left}tbody tr{cursor:pointer}tbody tr:hover{background:#f3f6f8}.row{display:flex;gap:.6rem;margin:.5rem 0}.grow{flex:1}pre{white-space:pre-wrap;background:#f5f5f5;padding:1rem;max-height:28rem;overflow:auto}.panel{border:1px solid #ddd;padding:1rem;margin:1rem 0}img{max-width:100%}
</style></head><body><h1>STATA-MCP Runs</h1>
<p>Bearer token stays in this browser tab only.</p><div class="row"><input class="grow" id="token" type="password" placeholder="Bearer token"><button id="load">Load runs</button></div>
<p id="message"></p><table><thead><tr><th>Created</th><th>Name</th><th>Status</th><th>Actor</th><th>ID</th></tr></thead><tbody id="runs"></tbody></table>
<section class="panel"><h2>Selected run</h2><p id="selected">Select run from history.</p><div class="row"><button id="files">Files</button><button id="log">Log</button><button id="results">Results</button><button id="graphs">Graphs</button><button id="cancel">Cancel</button></div><pre id="detail"></pre><div id="images"></div></section>
<h2>Prepare human run</h2><div class="row"><input class="grow" id="name" placeholder="descriptive-run-name"><input class="grow" id="intent" placeholder="Analysis intent"></div>
<textarea id="code" placeholder="Stata do-file content"></textarea><button id="prepare">Prepare run</button>
<section class="panel"><h2>Bounded data preview</h2><div class="row"><input class="grow" id="dataPath" placeholder="Project-relative dataset path"><input id="rows" type="number" min="0" max="20" value="10"><button id="preview">Preview</button></div><pre id="data"></pre></section>
<section class="panel"><h2>Compare runs</h2><div class="row"><input class="grow" id="left" placeholder="Left run ID"><input class="grow" id="right" placeholder="Right run ID"><button id="compare">Compare</button></div><pre id="comparison"></pre></section>
<script src="/dashboard.js"></script></body></html>"""
