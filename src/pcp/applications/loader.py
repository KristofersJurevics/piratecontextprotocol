"""Local installation of trusted operator-owned applications alongside one PCP database."""

from __future__ import annotations

import secrets
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from pcp.applications.anything import Endpoint
from pcp.applications.manifest import Link, identifier, parse_manifest
from pcp.applications.runtime import WORKSPACE, LocalApplication
from pcp.applications.snapshot import Snapshot

WEATHER = Path(__file__).with_name("weather")


def starter(app_id: str) -> dict[str, str]:
    identifier(app_id)
    if app_id == "weather":
        return {name: (WEATHER / name).read_text("utf-8") for name in ("manifest.yaml", "handlers.py")}
    return {
        "manifest.yaml": f"""interface: "0.1"
id: "{app_id}"
name: "{app_id.capitalize()}"
version: "1.0"
pcp: "0.5"
operations:
  - name: {app_id}/hello
    effect: READ
    parameters: {{name: TEXT}}
    handler: hello
    summary: Greet someone
landing_page:
  title: "{app_id.capitalize()}"
  operation: {app_id}/hello
  inputs: {{name: World}}
  fields: [message]
next:
  - key: HELLO
    caption: Greet the crew
    operation: {app_id}/hello
    inputs: {{name: crew}}
""",
        "handlers.py": 'def hello(name):\n    return {"message": f"Hello, {name}!"}\n',
    }


def load_package(folder: Path, installation: str = "") -> LocalApplication:
    """Load exactly the two documented files. Python has the permissions of this process."""
    manifest = parse_manifest((folder / "manifest.yaml").read_text("utf-8"))
    path = folder / "handlers.py"
    module = ModuleType(f"pcp_app_{manifest.id}_{installation}")
    module.__file__ = str(path)
    try:
        exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
        return LocalApplication(manifest, installation, vars(module))
    except Exception as exc:
        raise ValueError(f"{manifest.id}/handlers.py · {exc}") from exc


@lru_cache(maxsize=64)
def _load_installed(path: Path, installation: str):
    for filename, model in ((".endpoint.json", Endpoint), (".snapshot.json", Snapshot)):
        config = path / filename
        if config.is_file():
            app = model.model_validate_json(config.read_bytes()).application(installation)
            break
    else:
        app = load_package(path, installation)
    if app.id != path.name or (path / ".installation").read_text() != installation:
        raise ValueError("Application installation changed")
    return app


class Applications:
    def __init__(self, db_path: Path):
        self.root = Path(str(db_path.resolve()) + ".apps")

    def install(self, folder: Path) -> LocalApplication:
        return self._install(folder, None)

    def install_endpoint(self, endpoint: Endpoint) -> LocalApplication:
        return self._install(None, endpoint)

    def install_snapshot(self, snapshot: Snapshot) -> LocalApplication:
        return self._install(None, snapshot)

    def _install(self, folder: Path | None, endpoint: Endpoint | Snapshot | None) -> LocalApplication:
        self.root.mkdir(parents=True, exist_ok=True)
        installation = secrets.token_hex(16)
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            package = Path(tmp) / "package"
            package.mkdir(mode=0o700)
            if endpoint is not None:
                app = endpoint.application(installation)
                filename = ".snapshot.json" if isinstance(endpoint, Snapshot) else ".endpoint.json"
                (package / filename).write_text(endpoint.model_dump_json(), encoding="utf-8")
                (package / "manifest.yaml").write_text(endpoint.declaration(), encoding="utf-8")
            else:
                for name in ("manifest.yaml", "handlers.py"):
                    shutil.copyfile(folder / name, package / name)
                app = load_package(package, installation)
            target = self.root / app.id
            if target.exists():
                raise ValueError(f"{app.id} is already installed")
            (package / ".installation").write_text(installation)
            package.rename(target)
        return app

    def change(self, app_id: str, action: str) -> None:
        folder = self.root / identifier(app_id)
        if not (folder / ".installation").is_file() or folder.is_symlink():
            raise ValueError(f"Unknown application {app_id}")
        if action == "remove":
            # Never recursively delete an operator's source folder.
            files = (
                ".installation",
                ".disabled",
                ".endpoint.json",
                ".snapshot.json",
                "handlers.py",
                "manifest.yaml",
            )
            if any(path.name not in files for path in folder.iterdir()):
                raise ValueError(f"{app_id} contains files outside its package. Move them before removal.")
            for name in files:
                (folder / name).unlink(missing_ok=True)
            folder.rmdir()
        elif action == "disable":
            (folder / ".disabled").touch()
        elif action == "enable":
            self.get(app_id, include_disabled=True)
            (folder / ".disabled").unlink(missing_ok=True)
        else:
            raise ValueError("Invalid application action")

    def get(self, app_id: str, *, include_disabled: bool = False) -> LocalApplication:
        path = self.root / identifier(app_id)
        if not (path / ".installation").is_file() or path.is_symlink():
            raise ValueError(f"Application {app_id} is not installed")
        if not include_disabled and (path / ".disabled").exists():
            raise ValueError(f"Application {app_id} is disabled")
        return _load_installed(path, (path / ".installation").read_text())

    def resolve(self, link: Link | None):
        if link is None:
            return WORKSPACE
        try:
            app = self.get(link.id)
        except (OSError, ValueError):
            return None
        return app if app.installation == link.installation else None

    def catalog(self) -> list[dict]:
        out = [
            dict(id=WORKSPACE.id, name=WORKSPACE.name, version=WORKSPACE.version, enabled=True, builtin=True)
        ]
        for path in sorted(self.root.glob("*/.installation")):
            folder = path.parent
            try:
                if (folder / ".disabled").exists():
                    manifest = parse_manifest((folder / "manifest.yaml").read_text("utf-8"))
                    out.append(
                        dict(id=folder.name, name=manifest.name, version=manifest.version, enabled=False)
                    )
                    continue
                app = self.get(folder.name)
            except (OSError, ValueError):
                out.append(dict(id=folder.name, name=folder.name, version="?", enabled=False, broken=True))
                continue
            m = app.manifest
            out.append(
                dict(
                    id=app.id,
                    name=app.name,
                    version=app.version,
                    enabled=True,
                    title=m.title,
                    fields=m.fields,
                    inputs=m.inputs,
                    landing=m.operation,
                    operations=[
                        dict(
                            name=s.op,
                            effect=s.access.upper(),
                            summary=s.summary,
                            parameters=[dict(name=p.name, type=p.kind) for p in s.positionals],
                        )
                        for s in app.registry.all_specs()
                    ],
                )
            )
        return out
