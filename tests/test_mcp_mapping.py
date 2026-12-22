"""The same mapping must work across unrelated catalog shapes and changed result lengths."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from pcp.app import create_app
from pcp.applications import mcp
from pcp.applications.mcp_http import MCPError
from pcp.applications.mcp_mapping import Binding, columns, resolve
from pcp.applications.mcp_schema import checked_schema, controls, validate
from pcp.applications.snapshot import Snapshot
from pcp.cockpit import make_cockpit
from pcp.config import Settings
from pcp.storage import Storage

API = "/_cockpit/"
SOURCE = {"url": "https://demo.example/mcp", "token": "test-only-token"}


def post(ui, action, **data):
    return ui.post(
        API + "apps/mcp", headers={"X-PCP-Cockpit": "1"}, data={"action": action, "draft": json.dumps(data)}
    )


class Directory:
    version = "sample"
    schema_version = 1
    calls = []

    def catalog(self):
        return {
            "query": dict(
                name="query",
                annotations={"readOnlyHint": True},
                inputSchema={
                    "type": "object",
                    "properties": {
                        "active": {"type": "boolean"},
                        "date": {"type": "string", "format": "date"},
                        "score": {"type": "number", "minimum": self.schema_version},
                        "area": {"type": "string"},
                    },
                    "required": ["date", "score", "active", "area"],
                },
            )
        }

    def call(self, name, args):
        self.calls.append(args)
        return {
            "structuredContent": {
                "matches": [{"title": "June", "staff": "red"}, {"title": "July", "staff": "blue"}]
            }
        }


@pytest.fixture
def directory(monkeypatch, tmp_path):
    server = Directory()
    server.calls = []
    monkeypatch.setattr(mcp, "source", lambda *_: server)
    cfg = Settings(db_path=tmp_path / "app.db", mount_prefix="/pcp/0.4")
    db = Storage(cfg.db_path)
    ws = db.create_workspace(slug="test", name="Test")
    with TestClient(make_cockpit(cfg, db)) as ui:
        yield server, cfg, db, ws, ui


def setup(ui):
    catalog = post(ui, "discover", **SOURCE).json()
    return dict(
        **SOURCE,
        name="query",
        review=catalog["review"],
        confirmed=True,
        bindings={
            "date": {"mode": "agent"},
            "area": {"mode": "hidden"},
            "active": {"mode": "fixed", "value": False},
            "score": {"mode": "default", "value": 1.5},
        },
        arguments={"date": "2024-02-29", "score": 2.5},
        private={"area": "internal-zone"},
    )


def test_persistent_profile_and_scoped_grant(directory):
    server, cfg, db, ws, ui = directory
    draft = setup(ui)
    reply = post(ui, "capture", **draft).json()
    assert server.calls == [{"date": "2024-02-29", "score": 2.5, "area": "internal-zone", "active": False}]
    assert reply["columns"][0] == {"path": ["matches", None, "title"], "value": ["June", "July"]}
    selection = dict(
        id="results", name="Matches", capture=reply["capture"], fields={"books": len(reply["fields"])}
    )
    assert post(ui, "save_mapping", **selection).status_code == 200
    assert not db.list_grants(ws.id)
    data = next((db.applications.root / ".mappings").glob("*.json")).read_text()
    for secret in ("internal-zone", "test-only-token", "2024-02-29", "2.5", "staff", "June", "demo.example"):
        assert secret not in data
    assert post(ui, "install", **selection).status_code == 200
    req = dict(
        wid=ws.id,
        application="results",
        draft=json.dumps({"label": "Visitor", "inputs": {}, "fields": ["books"]}),
    )
    cap = ui.get(API + "links/compile", params=req).json()["cap"]
    with TestClient(make_cockpit(cfg, Storage(cfg.db_path))) as fresh:
        catalog = post(fresh, "discover", **SOURCE).json()
        assert catalog["tools"][0]["saved"]
        cfg_key = dict(review=catalog["review"], name="query")
        profile = post(fresh, "load", **cfg_key).json()["profile"]
        assert profile["outputs"] == {"books": ["matches", None, "title"]}
        assert profile["bindings"] == draft["bindings"]
        assert not post(fresh, "discover", url="https://another.example/mcp").json()["tools"][0]["saved"]
        server.schema_version = 2
        other = post(fresh, "discover", **SOURCE).json()
        assert post(fresh, "load", name="query", review=other["review"]).json()["profile"] == {"stale": True}
        assert post(fresh, "forget", **cfg_key).status_code == 200
        assert post(fresh, "load", **cfg_key).json()["profile"] is None
    with TestClient(create_app(cfg)) as agent:
        for _ in range(2):
            page = agent.get("/pcp/0.5/" + cap, headers={"Accept": "text/markdown"})
            assert 'books | ["June", "July"]' in page.text
            assert not any(
                term in page.text for term in ("staff", "internal-zone", "test-only-token", "2024-02-29")
            )
    assert len(server.calls) == 1


@pytest.mark.parametrize(
    "change",
    ["private", "fixed", "hidden", "extra", "invalid_date", "invalid_default", "fake_value", "missing"],
)
def test_mapping_rejects_invalid_overrides_before_invocation(directory, change):
    server, _, _, _, ui = directory
    draft = setup(ui)
    if change == "private":
        draft["private"]["active"] = True
    if change == "fixed":
        draft["arguments"]["active"] = True
    if change == "hidden":
        draft["arguments"]["area"] = "untrusted"
    if change == "extra":
        draft["arguments"]["other"] = True
    if change == "invalid_date":
        draft["arguments"]["date"] = "2025-02-29"
    if change == "invalid_default":
        draft["bindings"]["score"]["value"] = "bad"
    if change == "fake_value":
        draft["bindings"]["area"]["value"] = "hidden"
    if change == "missing":
        del draft["bindings"]["score"]
    assert post(ui, "capture", **draft).status_code == 422
    assert not server.calls


def test_bindings_preserve_omission_zero_and_null():
    bindings = {
        "a": Binding(mode="agent"),
        "b": Binding(mode="fixed", value=None),
        "c": Binding(mode="default", value=0),
        "d": Binding(mode="hidden"),
    }
    assert resolve(bindings, {}, {}) == {"b": None, "c": 0}
    assert resolve(bindings, {"c": False, "a": 0}, {"d": "private"}) == {
        "b": None,
        "c": False,
        "a": 0,
        "d": "private",
    }


def test_recursive_columns_never_expand_other_properties():
    data = [{"a.b": [{"*": "x", "private": True}, {}]}, {"a.b": []}, {}, {"a.b": [{"*": "z"}]}]
    template = [dict(path=[0, "a.b", 0, "*"])]
    grouped, limited = columns(data, template)
    assert not limited and grouped == [
        {"path": [None, "a.b", None, "*"], "value": [["x", None], [], None, ["z"]]}
    ]
    data.append({"a.b": [{"*": {"extra": "never"}}]})
    assert columns(data, template) == ([], False)
    with pytest.raises(ValidationError):
        Snapshot(id="test", name="Test", observed="2026-01-01T10:00:00Z", fields={"a": [{"private": True}]})


def test_schema_controls_local_definitions_and_nested_validation():
    spec = checked_schema(
        {
            "type": "object",
            "$defs": {
                "device": {
                    "type": "object",
                    "properties": {
                        "key": {"oneOf": [{"type": "integer"}, {"type": "string"}]},
                        "start": {"type": "string", "format": "date-time"},
                        "level": {"type": "number", "maximum": 1},
                        "labels": {"type": "array", "items": {"type": "string"}},
                        "metadata": {"type": "object", "additionalProperties": {"type": "boolean"}},
                    },
                    "required": ["level", "key"],
                }
            },
            "properties": {
                "devices": {"type": "array", "items": {"$ref": "#/$defs/device"}, "minItems": 1},
                "mode": {"enum": [True, 3, "auto"]},
                "extras": {"type": ["string", "null"]},
            },
        },
        inputs=True,
    )
    devices, mode, extras = controls(spec)
    assert devices["type"] == "list" and devices["item"]["type"] == "object"
    assert [c["type"] for c in devices["item"]["children"]] == ["choice", "string", "number", "list", "json"]
    assert mode["choices"] == [True, 3, "auto"] and extras["variants"][1]["type"] == "null"
    valid = {
        "key": "A1",
        "level": 0.5,
        "start": "2026-11-15T16:00:00+01:00",
        "labels": ["a", "b"],
        "metadata": {"x": False},
    }
    validate(spec, {"devices": [valid], "mode": True, "extras": None})
    for change in (
        {"level": 2.2},
        {"key": False},
        {"labels": [1]},
        {"metadata": {"x": 1}},
        {"start": "2026-01-01T00:00:00"},
    ):
        with pytest.raises(MCPError):
            validate(spec, {"devices": [valid | change]})


@pytest.mark.parametrize(
    "bad",
    [
        {"$ref": "https://other.example/schema.json"},
        {"$defs": {"r": {"$ref": "#/$defs/r"}}, "properties": {"value": {"$ref": "#/$defs/r"}}},
        {"oneOf": [{"format": "password"}]},
        {"items": {"writeOnly": True}},
        {"additionalProperties": {"$ref": "file:///sample.json"}},
    ],
)
def test_reject_unsafe_schema_features(bad):
    with pytest.raises(MCPError):
        checked_schema({"type": "object", **bad}, inputs=True)


@pytest.mark.parametrize(
    "url,name,values",
    [
        ("sample:library", "search_books", dict(collection="Fiction", limit=3)),
        (
            "sample:sensors",
            "inspect_sites",
            dict(
                at="2026-07-12T12:15:00Z",
                sites=[
                    dict(name="X", location={"longitude": 4.5, "latitude": 50}),
                    dict(name="Y", location="X1"),
                ],
                options={"metric": False},
            ),
        ),
    ],
)
def test_independent_catalog_examples(url, name, values):
    _, review = mcp.discover(url, "")
    result = mcp.capture(url, "", name, values, review[name])
    assert result
    with pytest.raises(MCPError):
        mcp.capture(url, "", name, {}, review[name])
