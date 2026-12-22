"""Application Interface 0.1 conformance and isolation through the real GET dispatcher."""

import base64
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.applications.loader import WEATHER, Applications, load_package, starter
from pcp.applications.manifest import parse_manifest
from pcp.cli import main
from pcp.cockpit import make_cockpit
from pcp.config import Settings
from pcp.identifiers import generate_nonce, hash_cap
from pcp.nbl.registry import ALL_BASIC_V05_MODULES, STANDARD_REGISTRY
from pcp.storage import Storage

COUNTER = """
name: Counter
pcp: "0.5"
version: 1.0
operations:
  - {name: counter/get, effect: READ, handler: value}
  - {name: counter/inc, effect: WRITE, handler: increment}
  - {name: counter/bad, effect: WRITE, handler: bad}
  - {name: counter/oops, effect: READ, handler: bad}
  - name: counter/book
    effect: WRITE
    handler: book
    parameters: {key: KEY, date: DATE, priority: PRIO, title: TEXT}
landing_page:
  title: Counter
  fields: [count]
next:
  - {key: INCREMENT, caption: Add one, operation: counter/inc}
"""
HANDLERS = """
def value(context):
    return {"count":context.get("count",0),"extra":"internal"}

def increment(context):
    context.set("count",value(context)["count"]+1)
    return {"total": value(context)["count"]}

def bad(context):
    context.set("count",500)
    raise RuntimeError("sensitive exception")

def book(key,date,priority,title,context):
    context.set(key,[title,date,priority])
    return {"title":title}
"""
READER = {"User-Agent": "Google", "Accept": "text/markdown"}


def package(path, manifest=COUNTER, handlers=HANDLERS):
    path.mkdir()
    (path / "manifest.yaml").write_text(manifest)
    (path / "handlers.py").write_text(handlers)
    return path


def issue(store, ws, app="counter", writable=True, **kwargs):
    modules, scope = store.app_access(app, writable=writable, **kwargs)
    cap, _ = store.create_grant(
        ws.id,
        protocol_version="0.5",
        modules=modules + ("core.attribution", "core.programs"),
        scope=scope,
        label="Marin",
    )
    return "/pcp/0.5/" + cap


def request(client, url, program, nonce=None):
    return client.get(f"{url}/n/{nonce or generate_nonce()}/b/{program}", headers={"Accept": "text/markdown"})


@pytest.fixture
def node(tmp_path):
    cfg = Settings(db_path=tmp_path / "node.db", mount_prefix="/pcp/0.4")
    store = Storage(cfg.db_path)
    ws = store.create_workspace(slug="crew", name="Crew")
    store.applications.install(package(tmp_path / "counter"))
    with TestClient(create_app(cfg, storage=store)) as client:
        yield client, store, ws, cfg


def test_read_write_receipts_and_replay(node):
    c, db, ws, _ = node
    url = issue(db, ws)
    first = c.get(url)
    assert "count | 0" in first.text and "internal" not in first.text
    assert "INCREMENT" in first.text and not re.search(r'href="[^"]+/counter/inc"', first.text)
    dry = request(c, url, "opt/dry_run/--/counter/inc")
    assert "DRY_RUN" in dry.text and "EFFECT: WRITE" in dry.text
    assert db.get_workspace_version(ws.id) == 0
    nonce = generate_nonce()
    program = "counter/inc/--/counter/get"
    r = request(c, url, program, nonce)
    assert r.status_code == 200 and "@1 total | 1" in r.text and "@2 count | 1" in r.text
    assert "GRANT_LABEL: Marin" in r.text and "RECEIPT" in r.text
    replay = request(c, url, program, nonce)
    assert "ALREADY_APPLIED" in replay.text and "total |" not in replay.text
    assert request(c, url, "counter/get", nonce).status_code == 409
    receipt = c.get(f"{url}/receipt/{nonce}").text
    assert "EXECUTED_STATE: v1" in receipt and "total |" not in receipt
    other = issue(db, ws, writable=False)
    assert c.get(f"{other}/receipt/{nonce}").status_code == 404
    assert "count | 1" in c.get(other).text
    assert "INCREMENT" not in c.get(other).text and "counter/inc" not in c.get(other + "/help").text
    assert "UNKNOWN_OP" in request(c, other, "counter/inc").text
    assert db.get_workspace_version(ws.id) == 1


def test_transaction_boundaries_and_workspaces(node):
    c, db, ws, _ = node
    url = issue(db, ws)
    assert "APPLICATION_ERROR" in request(c, url, "counter/oops").text
    failed = request(c, url, "counter/inc/--/counter/bad")
    assert "ROLLED_BACK" in failed.text and "sensitive exception" not in failed.text
    assert db.get_workspace_version(ws.id) == 0 and "count | 0" in c.get(url).text
    partial = request(c, url, "opt/lenient/--/counter/inc/--/counter/bad/--/counter/get")
    assert "BATCH_PARTIAL" in partial.text and "@3 count | 1" in partial.text
    assert db.get_workspace_version(ws.id) == 1
    other = issue(db, db.create_workspace(slug="other", name="Other"))
    assert "count | 0" in c.get(other).text
    good = "counter/book/cabin/2028-02-29/high/One%20%2F%20Two"
    for bad in (
        good.replace("cabin", "Cabin"),
        good.replace("2028", "2027"),
        good.replace("high", "unknown"),
    ):
        assert request(c, url, bad).status_code == 422
    assert 'title | "One / Two"' in request(c, url, good).text
    assert "UNCHANGED" in request(c, url, good).text
    assert db.get_workspace_version(ws.id) == 2


def test_guard_and_registered_program(node):
    c, db, ws, _ = node
    db.set_workspace_config(ws.id, {"expect_policy": "stateful"})
    url = issue(db, ws)
    assert "EXPECT_REQUIRED" in request(c, url, "counter/inc").text
    assert "opt/expect/v0/--/counter/inc" in c.get(url).text
    payload = base64.urlsafe_b64encode(b"opt/expect/v0/--/counter/inc").decode().rstrip("=")
    r = c.get(f"{url}/p/put/{generate_nonce()}/{payload}")
    short = r.headers["Location"]
    assert c.get(short).status_code == 200 and db.get_workspace_version(ws.id) == 0
    assert "total | 1" in c.get(short + "/run").text
    assert "ALREADY_APPLIED" in c.get(short + "/run").text
    assert "VERSION_CONFLICT" in request(c, url, "opt/expect/v0/--/counter/inc").text
    assert c.get(url + "/history").status_code == 404


def test_concurrent_retries_commit_one_change(node):
    c, db, ws, _ = node
    url = issue(db, ws)
    nonce = generate_nonce()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: request(c, url, "counter/inc", nonce), range(5)))
    assert all(r.status_code == 200 for r in results)
    assert sum("ALREADY_APPLIED" in r.text for r in results) == 4
    assert db.get_workspace_version(ws.id) == 1


def test_application_boundary_and_lifecycle(node):
    c, db, ws, cfg = node
    cap, g = db.create_grant(ws.id, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    native = "/pcp/0.5/" + cap
    assert g.application.id == "workspace" and g.application.registry is STANDARD_REGISTRY
    assert "NOTE_CREATED" in request(c, native, "note/add/PRIVATE").text
    assert "UNKNOWN_OP" in request(c, native, "counter/inc").text
    url = issue(db, ws)
    for path in ("", "/help", "/s/" + generate_nonce()):
        view = c.get(url + path, headers=READER)
        assert view.status_code == 200 and "op=" in view.text and "PRIVATE" not in view.text
        assert "http://" not in view.text and "note/read" not in view.text
    for path in ("/list/notes", "/read/note/1"):
        assert c.get(url + path).status_code == 404 and "PRIVATE" not in c.get(url + path).text
    assert "UNKNOWN_OP" in request(c, url, "note/read/1").text
    assert "UNKNOWN_OP" in request(c, url, "counter/inc/--/note/add/oops").text
    assert c.get(url.replace("/0.5/", "/0.4/")).status_code == 404
    apps = Applications(cfg.db_path)
    assert "total | 1" in request(c, url, "counter/inc").text
    assert "count | 1" in c.get(url, headers=READER).text
    apps.change("counter", "disable")
    assert c.get(url, headers=READER).status_code == 404
    assert request(c, url, "counter/inc").status_code == 404
    assert "PRIVATE" in c.get(native).text
    apps.change("counter", "enable")
    assert "count | 1" in c.get(url, headers=READER).text
    apps.change("counter", "remove")
    apps.install(cfg.db_path.parent / "counter")
    assert c.get(url).status_code == 404
    fresh = issue(db, ws)
    assert "count | 0" in c.get(fresh).text
    db.revoke_grant(str(db.list_grants()[-1].id))
    assert c.get(fresh).status_code == 404


def test_independent_cli_package_and_restart(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PCP_DB_PATH", str(tmp_path / "local.db"))
    monkeypatch.setenv("PCP_MOUNT_PREFIX", "/pcp/0.4")
    monkeypatch.setenv("PCP_MOUNT_PREFIX_V05", "/pcp/0.5")
    assert main(["app", "init", "greeting"]) == 0
    assert main(["app", "init", "greeting"]) == 1
    assert main(["app", "check", "greeting"]) == 0
    assert main(["app", "install", "greeting"]) == 0
    assert main(["app", "install", "greeting"]) == 1
    assert main(["app", "example", "weather"]) == 0
    assert main(["app", "list"]) == 0
    assert main(["workspace", "create", "--slug", "demo", "--name", "Demo"]) == 0
    args = ["grant", "create", "--application", "greeting", "--input", "name=Lisbon", "--profile", "read"]
    assert main(args + ["--pcp-version", "0.4"]) == 1
    assert main(args + ["--history"]) == 1
    assert main(args) == 0
    cap = capsys.readouterr().out.strip().split("/")[-1]
    path = "/pcp/0.5/" + cap
    (tmp_path / "greeting" / "handlers.py").write_text("raise RuntimeError('source changed')")
    with TestClient(create_app(Settings.from_env())) as c:
        assert "Hello, Lisbon!" in c.get(path).text
        for action, status in [("disable", 404), ("enable", 200), ("remove", 404)]:
            assert main(["app", action, "greeting"]) == 0
            assert c.get(path).status_code == status


def test_cockpit_builder_and_offline_example(node):
    public, db, ws, cfg = node
    assert public.get("/_cockpit/apps/manage?app=weather&action=install").status_code == 404
    with TestClient(make_cockpit(cfg, db)) as c:
        root = "/_cockpit/"
        archive = c.get(root + "apps/starter?app=weather")
        with ZipFile(io.BytesIO(archive.content)) as z:
            assert z.read("weather/handlers.py") == (WEATHER / "handlers.py").read_bytes()
        assert c.get(root + "apps/manage?app=weather&action=install").status_code == 200
        assert c.get(root + "apps/manage?app=../bad&action=install").status_code == 422
        state = c.get(root + "state").json()
        assert state["applications"][-1]["landing"] == "weather/current"
        assert "weather/current" in state["operations"]
        assert any(o["module"] == "app.weather" for o in c.get(root + "configuration").json()["registry"])
        draft = {"label": "Crew", "inputs": {"city": "Tromsø <b> / ```"}, "fields": ["city", "forecast"]}
        params = {"wid": ws.id, "application": "weather", "draft": json.dumps(draft)}
        preview = c.get(root + "links/preview", params=params).json()
        assert "Tromsø" in preview["markdown"] and "&lt;b&gt;" in preview["html"]
        assert "humidity" not in preview["markdown"] and not db.list_grants()
        assert preview["next"][:2] == ["LISBON", "OSLO"]
        assert (
            c.get(
                root + "links/compile", params={**params, "draft": json.dumps({**draft, "fields": []})}
            ).status_code
            == 422
        )
        result = c.get(root + "links/compile", params=params).json()
        url = "/pcp/0.5/" + result["cap"]
        assert preview["rows"][0] in public.get(url, headers=READER).text
        assert "humidity" not in request(public, url, "weather/current/London").text
        args = {"wid": ws.id, "grant": result["id"]}
        steps = c.get(root + "plan", params={**args, "program": "weather/current/Paris"}).json()["steps"]
        assert steps[0]["args"] == ["Paris"]
        targets = c.get(root + "links/targets", params=args).json()
        assert "Lisbon" in public.get(url + targets[0]["path"]).text
        assert c.get(root + "apps/manage?app=weather&action=disable").status_code == 200
        assert c.get(root + "links/targets", params=args).status_code == 404
        assert (
            c.get(root + "identify", params={"digest": hash_cap(result["cap"])}).json()["status"]
            == "Unavailable"
        )


@pytest.mark.parametrize(
    "old,new",
    [
        ("counter/inc", "note/add"),
        ("counter/inc", "opt/one"),
        ("counter/inc", "mcp/run"),
        ("counter/inc", "counter/get"),
        ("effect: READ", "effect: HACK"),
        ("key: KEY", "key: SECRET"),
        ("fields: [count]", "fields: [count, count]"),
        ('pcp: "0.5"', "pcp: 0.4"),
        ("fields: [count]", "fields: [count]\n  operation: counter/inc"),
        ("name: Counter", "name: Counter\nname: Shadow"),
        ("name: Counter", "name: Counter\ninterface: 0.2"),
        ("operation: counter/inc", "operation: counter/unknown"),
        ("key: INCREMENT", "key: HELP"),
    ],
)
def test_bad_manifest_rejected_before_registration(old, new):
    with pytest.raises(ValueError):
        parse_manifest(COUNTER.replace(old, new))


def test_drop_in_without_defaults_and_handler_failure(tmp_path):
    manifest = starter("weather")["manifest.yaml"].replace("  inputs: {city: Hamburg}\n", "")
    path = package(tmp_path / "weather", manifest, "def get_weather(city): return {'city':city}")
    app = load_package(path)
    with pytest.raises(ValueError):
        app.manifest.link("one")
    assert app.manifest.link("two", {"city": "Bremen"}).inputs == {"city": "Bremen"}
    (path / "handlers.py").write_text("def get_weather(other): return {}")
    with pytest.raises(ValueError, match="parameters"):
        load_package(path)
    (path / "handlers.py").write_text("async def get_weather(city): return {}")
    with pytest.raises(ValueError, match="synchronous"):
        load_package(path)


def test_custom_app_smoke_and_preview_do_not_touch_real_state(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "live.db"
    monkeypatch.setenv("PCP_DB_PATH", str(db_path))
    marker = tmp_path / "invoked"
    manifest = starter("weather")["manifest.yaml"].replace("  inputs: {city: Hamburg}\n", "")
    handlers = f"""
from pathlib import Path
def get_weather(city):
    Path({str(marker)!r}).write_text(city)
    return dict(city=city,temperature=10,humidity=0,forecast="sun")
"""
    path = package(tmp_path / "weather", manifest, handlers)
    cmd = ["app", "check", str(path)]
    assert main(cmd) == 0 and not marker.exists()
    assert main(cmd + ["--smoke"]) == 1
    assert main(cmd + ["--smoke", "--input", "city=Kyoto"]) == 0
    assert marker.read_text() == "Kyoto" and "both views" in capsys.readouterr().out
    assert not db_path.exists() and not Applications(db_path).root.exists()
    marker.unlink()
    cfg = Settings(db_path=db_path, mount_prefix="/pcp/0.4")
    db = Storage(db_path)
    ws = db.create_workspace(slug="test", name="Sample")
    db.applications.install(path)
    url = issue(db, ws, app="weather", inputs={"city": "Madrid"})
    with TestClient(create_app(cfg, storage=db)) as c:
        assert c.head(url).status_code == 200
        assert c.get(url + "/help").status_code == 200
        assert request(c, url, "unknown/read").status_code == 422
        assert "DRY_RUN" in request(c, url, "opt/dry_run/--/weather/current/Bonn").text
        assert not marker.exists()
        assert "Madrid" in c.get(url, headers=READER).text and marker.read_text() == "Madrid"
        marker.unlink()
        assert c.get(url, headers=READER).status_code == 200 and marker.exists()


def test_disabled_and_reinstalled_apps_do_not_inherit_grants(node):
    c, db, ws, cfg = node
    url = issue(db, ws)
    grant = db.list_grants()[0]
    db.applications.change("counter", "disable")
    with pytest.raises(ValueError):
        db.rotate_grant(str(grant.id))
    assert not db.list_grants()[0].revoked
    with TestClient(make_cockpit(cfg, db)) as cockpit:
        assert cockpit.get("/_cockpit/status").json()["database"]["grants"] == 0
    db.applications.change("counter", "enable")
    rotated, _ = db.rotate_grant(str(grant.id))
    assert c.get(url).status_code == 404
    assert c.get("/pcp/0.5/" + rotated).status_code == 200


def test_missing_landing_fields_are_reported(tmp_path, monkeypatch):
    cfg = Settings(db_path=tmp_path / "test.db", mount_prefix="/pcp/0.4")
    monkeypatch.setenv("PCP_DB_PATH", str(cfg.db_path))
    path = package(
        tmp_path / "oops",
        handlers=HANDLERS.replace('return {"count":context.get', 'return {"missing":context.get'),
    )
    assert main(["app", "check", str(path), "--smoke"]) == 1
    db = Storage(cfg.db_path)
    ws = db.create_workspace(slug="test", name="Sample")
    db.applications.install(path)
    url = issue(db, ws)
    with TestClient(create_app(cfg, storage=db)) as c:
        result = c.get(url)
        assert result.status_code == 500 and "APPLICATION_ERROR" in result.text
        assert "internal" not in result.text
        assert c.get(url + "/help").status_code == 200


def test_long_landing_input_uses_node_limits(tmp_path):
    cfg = Settings(db_path=tmp_path / "large.db", max_text_bytes=2500, max_url_bytes=4000)
    store = Storage(cfg.db_path)
    store.applications.install(WEATHER)
    ws = store.create_workspace(slug="test", name="Test")
    city = "A" * 2100
    with TestClient(make_cockpit(cfg, store)) as c:
        draft = {"label": "Agent", "inputs": {"city": city}, "fields": ["city"]}
        params = {"wid": ws.id, "application": "weather", "draft": json.dumps(draft)}
        assert city in c.get("/_cockpit/links/preview", params=params).json()["rows"][0]
        result = c.get("/_cockpit/links/compile", params=params).json()
        assert city in c.get("/0.5/" + result["cap"]).text
        assert city in c.get("/_cockpit/state").json()["grants"][0]["example"]
