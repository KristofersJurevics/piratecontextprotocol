"""Local catalog controls. User supplied Python can only be installed at the CLI."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from fastapi import FastAPI, HTTPException, Response

from pcp.applications.loader import starter
from pcp.storage import Storage


def add_app_routes(api: FastAPI, store: Storage):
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
