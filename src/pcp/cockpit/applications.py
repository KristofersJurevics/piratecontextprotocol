"""Local catalog controls. User supplied Python can only be installed at the CLI."""

import asyncio
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import ValidationError

from pcp.applications.anything import Endpoint
from pcp.applications.loader import starter
from pcp.cockpit.mcp import add_mcp_routes
from pcp.storage import Storage


async def owner_form(request: Request):
    # Admin POST data is already validated and decoded into query_params by WebAdmin.
    if request.scope.get("pcp_admin"):
        return request.query_params
    if request.headers.get("x-pcp-cockpit") != "1":
        raise HTTPException(403, "Use the local cockpit.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 128 * 1024:
            raise HTTPException(413, "Request too large.")
    if not body.isascii():
        raise HTTPException(400, "Expected URL-encoded form data.")
    return {k: v[0] for k, v in parse_qs(body.decode("ascii")).items()}


def add_app_routes(api: FastAPI, store: Storage, *, demo: bool = False):
    if not demo:
        add_mcp_routes(api, store, owner_form)

        @api.post("/apps/anything")
        async def connect(request: Request):
            data = await owner_form(request)
            try:
                endpoint = Endpoint.model_validate_json(data.get("draft", ""))
                if data.get("action") == "inspect":
                    return {"fields": await asyncio.to_thread(endpoint.inspect)}
                if data.get("action") == "install":
                    app = await asyncio.to_thread(store.applications.install_endpoint, endpoint)
                    return {"id": app.id}
                raise ValueError("Choose inspect or install.")
            except ValidationError:
                raise HTTPException(422, "Check the connection settings and field names.") from None
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except OSError:
                raise HTTPException(422, "Could not install this connection.") from None

    @api.get("/apps/starter")
    def download(app: str):
        try:
            files = starter(app)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        content = BytesIO()
        with ZipFile(content, "w") as archive:
            for name, text in files.items():
                archive.writestr(f"{app}/{name}", text)
        return Response(
            content.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{app}.zip"'},
        )

    @api.state.action("/apps/manage")
    def manage(app: str, action: str):
        try:
            if action == "install":
                with TemporaryDirectory() as tmp:
                    for name, text in starter(app).items():
                        (Path(tmp) / name).write_text(text, encoding="utf-8")
                    store.applications.install(Path(tmp))
            else:
                store.applications.change(app, action)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None
        return {"id": app}
