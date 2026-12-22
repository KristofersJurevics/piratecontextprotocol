"""Per-link entry projections, visible through the ordinary PCP listener."""

import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.cockpit import make_cockpit
from pcp.config import Settings
from pcp.nbl.registry import ALL_BASIC_V05_MODULES
from pcp.storage import Storage


@pytest.fixture
def links(tmp_path, clock):
    cfg = Settings(
        db_path=tmp_path / "links.db", mount_prefix="/pcp/0.4", public_base_origin="https://node.example"
    )
    store = Storage(cfg.db_path, clock=clock)
    ws = store.seed_nordlicht_v05_workspace()
    with TestClient(make_cockpit(cfg, store)) as owner, TestClient(create_app(cfg, storage=store)) as public:
        yield owner, public, store, ws.id


def link(owner, wid, draft, action="compile", **args):
    return owner.get("/_cockpit/links/" + action, params={"wid": wid, "draft": json.dumps(draft), **args})


def issue(owner, wid, draft):
    response = link(owner, wid, draft)
    assert response.status_code == 200, response.status_code
    return "/pcp/0.5/" + response.json()["cap"]


def pick(name, *ids):
    return {"name": name, "mode": "pick", "ids": [str(i) for i in ids]}


def test_preview_is_inert_and_uses_same_evidence_as_entry(links):
    owner, public, store, wid = links
    draft = {
        "label": "ChatGPT",
        "access": "read",
        "layout": {
            "title": "Print handover",
            "brief": "Review <b>the quote</b>\n```\n# fake heading",
            "sections": [{"name": "tasks", "mode": "open"}, pick("notes", 1, 2), {"name": "memory"}],
            "priority": ["NOTE_2", "TASK_3"],
            "quote": True,
            "searches": True,
        },
    }
    for reader in [False, True]:
        preview = link(owner, wid, draft, "preview", reader=reader).json()
        assert preview["next"][:2] == ["NOTE_2", "TASK_3"]
        assert preview["rows"][1].startswith("task.3 | OPEN")
        assert "EUR 8000" in preview["html"] and "SAVED SEARCH" in preview["html"]
        assert "task.2" not in preview["html"]
        assert "<b>the quote</b>" not in preview["html"] and "&lt;b&gt;" in preview["html"]
        assert (
            "op=" in preview["markdown"] if reader else "https://node.example/pcp/0.5/" in preview["markdown"]
        )
        assert preview["bytes"] == len(preview["html"].encode())
        assert not store.list_grants(wid)
    assert store.get_workspace_version(wid) == 5
    url = issue(owner, wid, draft)
    for path in [url, url + "/s/" + "s" * 16]:
        actual = public.get(path, headers={"User-Agent": "Google", "Accept": "text/markdown"})
        assert actual.status_code == 200 and "op=" in actual.text
        assert "\n".join(preview["rows"]) in actual.text
        assert "Print handover" in actual.text and "https://" not in actual.text
    assert public.get(url + "/read/note/3").status_code == 200
    assert public.get(url + "/n/" + "B" * 16 + "/b/note/add/Hidden").status_code == 422
    assert store.get_workspace_version(wid) == 5


def test_selected_access_follows_all_paths_and_hides_references(links):
    owner, public, store, wid = links
    cap, _ = store.create_grant(wid, protocol_version="0.5", modules=ALL_BASIC_V05_MODULES)
    direct = "/pcp/0.5/" + cap
    assert (
        public.get(
            direct + "/n/" + "X" * 16 + "/b/task/add/Linked/ref=note.2/--/dd/reply/1/Reply/ref=note.2"
        ).status_code
        == 200
    )
    draft = {
        "label": "Reader",
        "access": "selected",
        "layout": {"sections": [pick("notes", 1), pick("tasks", 4), pick("board", 2)], "quote": True},
    }
    url = issue(owner, wid, draft)
    for suffix in [
        "",
        "/help",
        "/list/board",
        "/list/tasks",
        "/read/task/4",
        "/read/dd/2",
        "/n/" + "P" * 16 + "/b/task/read/4/--/dd/read/2",
    ]:
        r = public.get(url + suffix)
        assert r.status_code == 200
        assert not any(
            v in r.text
            for v in ("note.2", "dd.1", "task.3", "500 copies", "EUR 8000", "mem/read", "REVIEW ·")
        )
    assert public.get(url + "/list/notes").status_code == 200
    for suffix in ["/read/note/2", "/read/task/3", "/read/dd/1", "/history", "/p/new/" + "N" * 16]:
        assert public.get(url + suffix).status_code == 404
    assert public.get(url + "/n/" + "N" * 16 + "/b/note/read/2").status_code == 404
    assert "MATCHES: none" in public.get(url + "/n/" + "X" * 16 + "/b/note/search/copies").text
    assert "note.2" in public.get(direct).text


def test_link_specific_live_data_picks_and_persistence(links, clock):
    owner, public, store, wid = links
    live = issue(
        owner,
        wid,
        {
            "label": "Writer",
            "access": "write",
            "history": True,
            "programs": True,
            "layout": {"sections": [{"name": "notes", "count": 1}]},
        },
    )
    assert "note.3" in public.get(live).text and "note.1" not in public.get(live).text
    assert "core.history" in public.get(live).text and "core.programs" in public.get(live).text
    prog = "/--/".join("note/add/Entry" + str(n) for n in range(7))
    assert public.get(live + "/n/" + "N" * 16 + "/b/" + prog).status_code == 200
    assert "note.10" in public.get(live).text and "note.9" not in public.get(live).text
    for i in range(2):
        mem = "/--/".join(f"mem/set/key{i}{n}/value{i}{n}" for n in range(8))
        assert public.get(live + "/n/" + str(i) * 16 + "/b/" + mem).status_code == 200
    draft = {
        "label": "Lookout",
        "access": "selected",
        "ttl": 3600,
        "layout": {
            "title": "Archive",
            "sections": [pick("memory", "key17"), pick("notes", 1, 9)],
            "priority": ["MEM_KEY17"],
        },
    }
    url = issue(owner, wid, draft)
    cfg = Settings(db_path=store.db_path, mount_prefix="/pcp/0.4", public_base_origin="https://node.example")
    with TestClient(create_app(cfg, storage=Storage(cfg.db_path, clock=clock))) as fresh:
        r = fresh.get(url)
        assert r.status_code == 200 and r.text.index("value17") < r.text.index("note.1") < r.text.index(
            "note.9"
        )
        assert "value00" not in r.text and "note.10" not in r.text
        assert fresh.get(url + "/n/" + "A" * 16 + "/b/mem/read/key00").status_code == 404
        assert fresh.get(url + "/n/" + "A" * 16 + "/b/mem/read/key17").status_code == 200
        clock.advance(3600)
        assert fresh.get(url).status_code == 404
        assert fresh.get(live).status_code == 200


def test_template_and_revocation(links):
    owner, public, store, wid = links
    draft = {
        "label": "Archivist",
        "access": "selected",
        "layout": {"title": "A", "sections": [pick("notes", 1)]},
    }
    one = link(owner, wid, draft).json()
    url = "/pcp/0.5/" + one["cap"]
    catalog = owner.get("/_cockpit/links/catalog", params={"wid": wid, "source": one["id"]}).json()
    assert catalog["draft"]["layout"]["title"] == "A" and one["cap"] not in str(catalog)
    catalog["draft"]["layout"]["title"] = "B"
    other = issue(owner, wid, catalog["draft"])
    assert "# A\n" in public.get(url, headers={"Accept": "text/markdown"}).text
    assert "# B\n" in public.get(other, headers={"Accept": "text/markdown"}).text
    assert owner.get("/_cockpit/revoke", params={"wid": wid, "grant": one["id"]}).status_code == 200
    assert public.get(url).status_code == 404 and public.get(other).status_code == 200
    assert public.get("/_cockpit/links/catalog?wid=1").status_code == 404


@pytest.mark.parametrize(
    "layout",
    [
        {"sections": [{"name": "notes"}]},
        {"sections": [pick("notes")]},
        {"sections": [pick("tasks", 1)], "priority": ["note/add/NotAControl"]},
        {"sections": [pick("notes", 1), pick("notes", 2)]},
        {"sections": [pick("notes", 9999)]},
        {"sections": [pick("unknown", 1)]},
    ],
)
def test_bad_drafts_never_create_a_grant(links, layout):
    owner, _, store, wid = links
    r = link(owner, wid, {"label": "Invalid", "access": "selected", "layout": layout})
    assert r.status_code in {409, 422}
    assert not store.list_grants()


def test_copy_targets_are_only_advertised_reads(links):
    owner, public, store, wid = links
    issued = link(
        owner,
        wid,
        {
            "label": "Agent",
            "access": "write",
            "ttl": 86400,
            "layout": {
                "sections": [
                    {"name": "notes", "count": 3},
                    {"name": "tasks"},
                    {"name": "board"},
                    {"name": "memory"},
                ],
                "quote": True,
                "searches": True,
            },
        },
    ).json()
    args = {"wid": wid, "grant": issued["id"]}
    targets = owner.get("/_cockpit/links/targets", params=args).json()
    assert {"NOTE_2", "TASK_3", "REVIEW", "HELP"} <= {t["key"] for t in targets}
    # The Nordlicht STATUS preset and the generated memory read have the same intent.
    assert sum(t["path"].endswith("/mem/read/status") for t in targets) == 1
    for t in targets:
        assert issued["cap"] not in t["path"]
        assert public.get("/pcp/0.5/" + issued["cap"] + t["path"]).status_code == 200
    assert store.get_workspace_version(wid) == 5
    with closing(store._connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 0
    template = owner.get("/_cockpit/links/catalog", params={"wid": wid, "source": issued["id"]}).json()
    assert template["draft"]["ttl"] == 86400
    store.revoke_grant(str(issued["id"]))
    assert owner.get("/_cockpit/links/targets", params=args).status_code == 404


def test_open_work_and_live_changes(links):
    owner, public, store, wid = links
    writer, _ = store.create_grant(wid, protocol_version="0.5", modules=ALL_BASIC_V05_MODULES)
    url = issue(
        owner,
        wid,
        {
            "label": "Review",
            "layout": {
                "sections": [{"name": "tasks", "mode": "open", "count": 1}, {"name": "board", "mode": "open"}]
            },
        },
    )
    headers = {"User-Agent": "Google"}
    page = public.get(url, headers=headers)
    assert "task.3" in page.text and "task.2" not in page.text
    change = public.get(
        "/pcp/0.5/" + writer + "/n/" + "Z" * 16 + "/b/task/done/3/--/dd/claim/1/--/task/add/Proof"
    )
    assert change.status_code == 200
    new_page = public.get(url, headers=headers)
    assert "Proof" in new_page.text and "task.3" not in new_page.text and "dd.1" not in new_page.text
    assert public.get(url + "/read/task/3").status_code == 200
