"""Run one sample on loopback with an empty database. Stop with Ctrl+C."""

import argparse
import socket
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from pcp.app import create_app
from pcp.applications.loader import starter
from pcp.config import Settings
from pcp.storage import Storage

EXAMPLES = ("greetings", "weather", "counter", "relay")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", choices=EXAMPLES, nargs="?", default="weather")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pcp-kit-") as directory, socket.socket() as sock:
        scratch = Path(directory)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        cfg = Settings(db_path=scratch / "example.db", mount_prefix="/pcp/0.4", public_base_origin=origin)
        store = Storage(cfg.db_path)
        kit = Path(__file__).resolve().parent
        samples = kit if (kit / "requirements.txt").exists() else kit.parent / "examples"
        folder = samples / args.sample
        if not folder.is_dir() and args.sample in ("greetings", "weather"):
            # In a source checkout both starters are supplied by the installed wheel.
            folder = scratch / args.sample
            folder.mkdir()
            for name, content in starter(args.sample).items():
                (folder / name).write_text(content, encoding="utf-8")
        app = store.applications.install(folder)
        ws = store.create_workspace(slug="sample", name="Sample", config={"expect_policy": "all"})
        labels = ("Buyer", "Dispatch") if args.sample == "relay" else ("Visitor",)
        print(f"{app.name} · temporary local node · links expire in 30 minutes")
        modules, scope = store.app_access(app.id, writable=args.sample in ("counter", "relay"))
        for label in labels:
            cap, _ = store.create_grant(
                ws.id,
                protocol_version="0.5",
                modules=modules + ("core.attribution",),
                scope=scope,
                label=label,
                ttl_seconds=1800,
            )
            print(f"{label}  {origin}{cfg.normalized_prefix_v05}/{cap}", flush=True)
        print("Open a link in your browser. Ctrl+C discards this workspace.", flush=True)
        config = uvicorn.Config(create_app(cfg, storage=store), access_log=False, log_level="warning")
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass  # The temporary directory and listening socket have been closed.
