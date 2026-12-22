"""Local operator commands. No package repository or running node is needed."""

import argparse
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from pcp.applications.loader import WEATHER, Applications, load_package, starter
from pcp.config import Settings


def add_commands(sub):
    parser = sub.add_parser("app", help="Manage local PCP applications")
    parser.set_defaults(func=run)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "check", "install"):
        p = commands.add_parser(name)
        p.add_argument("folder", type=Path, help="Local package folder")
        if name == "check":
            p.add_argument(
                "--smoke", action="store_true", help="Run the landing READ in a temporary workspace"
            )
            p.add_argument("--input", action="append", default=[], metavar="NAME=VALUE", help="Landing input")
    for name in ("disable", "enable", "remove"):
        commands.add_parser(name).add_argument("id")
    commands.add_parser("list")
    commands.add_parser("example", help="Install the bundled offline example").add_argument(
        "id", choices=("weather",)
    )


def inputs(pairs: list[str]) -> dict[str, str]:
    result = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not key or not sep or key in result:
            raise ValueError("Supply each --input once as NAME=VALUE")
        result[key] = value
    return result


def smoke(path: Path, values: dict[str, str]):
    """Exercise an isolated grant with both renderers, including action binding."""
    from pcp.nbl.types import Limits
    from pcp.storage import Storage
    from pcp.v05 import build_entry_page, render_v05_html, render_v05_markdown

    with TemporaryDirectory(prefix="pcp-check-") as tmp:
        cfg = replace(Settings.from_env(), db_path=Path(tmp) / "check.db")
        store = Storage(cfg.db_path)
        app = store.applications.install(path)
        ws = store.create_workspace(slug="sample", name="Sample")
        modules, scope = store.app_access(
            app.id,
            writable=True,
            inputs=values,
            limits=Limits(cfg.max_batch_ops, cfg.max_text_bytes, cfg.max_url_bytes),
        )
        cap, grant = store.create_grant(ws.id, protocol_version="0.5", modules=modules, scope=scope)
        _, snap = store.read_entry_snapshot(cap)
        if snap.app_result.status != "OK":
            raise ValueError("Landing READ failed. Check the handler and all declared fields.")
        for mode in ("operator", "reader"):
            page = build_entry_page(
                grant=grant,
                snap=snap,
                settings=cfg,
                now_ts=store.clock(),
                base_b=f"https://node.example{cfg.normalized_prefix_v05}/{cap}",
                reader_mode=mode == "reader",
            )
            render_v05_html(page, view_mode=mode).encode()
            render_v05_markdown(page, view_mode=mode).encode()
        print("Landing READ, HTML and Markdown passed in both views")
        return app


def run(args: argparse.Namespace) -> int:
    apps = Applications(Settings.from_env().db_path)
    try:
        if args.action == "init":
            files = starter(args.folder.name)
            args.folder.mkdir(parents=True, exist_ok=False)
            for name, source in files.items():
                (args.folder / name).write_text(source, encoding="utf-8")
            print(f"Created {args.folder} · edit manifest.yaml and handlers.py")
        elif args.action == "list":
            for app in apps.catalog():
                state = (
                    "built-in"
                    if app.get("builtin")
                    else "broken"
                    if app.get("broken")
                    else "enabled"
                    if app["enabled"]
                    else "disabled"
                )
                print(app["id"], app["name"], app["version"], state, sep="\t")
        elif args.action in ("install", "check", "example"):
            path = WEATHER if args.action == "example" else args.folder
            check = args.action == "check"
            if check and args.smoke:
                app = smoke(path, inputs(args.input))
            elif check and args.input:
                raise ValueError("Use --smoke to test landing inputs")
            else:
                app = load_package(path) if check else apps.install(path)
            print("Valid" if check else "Installed", app.id, app.version)
            for spec in app.registry.all_specs():
                print(spec.signature_v05)
        else:
            apps.change(args.id, args.action)
            print(args.action, args.id)
        return 0
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
