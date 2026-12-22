"""Synthetic fixtures shared by the demo cockpit, CLI and conformance tests."""

from typing import Any

from pcp.storage import Storage, WorkspaceRecord, epoch_to_iso


def seed_demo_workspace(store: Storage, slug: str = "demo") -> WorkspaceRecord:
    existing = store.get_workspace_by_slug(slug)
    if existing is not None:
        return existing
    ws = store.create_workspace(
        slug=slug,
        name="Test PCP Workspace",
        project="Nordlicht",
        initial_version=0,
    )
    now_iso = epoch_to_iso(store.clock())
    conn = store._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        notes_data = [
            "Decision: EUR 16 per copy from Dec 20 (formerly EUR 14).",
            "Quantity confirmed: 500 copies for Q1 batch (total EUR 8,000; +EUR 1,000 vs prior quote).",
            "Remember to buy coffee beans for the EU AI lab (Straße der Forschung).",
        ]
        for text in notes_data:
            nid = store._allocate_id(conn, ws.id, "note")
            conn.execute(
                "INSERT INTO notes (workspace_id, id, content, revision, deleted, created_at, updated_at) VALUES (?, ?, ?, 1, 0, ?, ?)",
                (ws.id, nid, text, now_iso, now_iso),
            )
        tasks_data = [
            ("Update the quote for Project Nordlicht", "high", "2026-12-22", "note", 1),
            ("Test NBL 0.1 batch with @1 slot reference", "normal", None, None, None),
            ("Test two-step ticket confirm and expiry", "normal", None, None, None),
        ]
        for title, prio, due, rt, rid in tasks_data:
            tid = store._allocate_id(conn, ws.id, "task")
            conn.execute(
                "INSERT INTO tasks (workspace_id, id, title, status, prio, due, ref_type, ref_id, revision, deleted, created_at) VALUES (?, ?, ?, 'OPEN', ?, ?, ?, ?, 1, 0, ?)",
                (ws.id, tid, title, prio, due, rt, rid, now_iso),
            )
        did = store._allocate_id(conn, ws.id, "dd")
        conn.execute(
            "INSERT INTO board_posts (workspace_id, id, content, status, parent_id, ref_type, ref_id, deleted, created_at) VALUES (?, ?, ?, 'OPEN', NULL, 'note', 1, 0, ?)",
            (ws.id, did, "Check the EUR 16 price change and confirm quote total.", now_iso),
        )
        conn.execute(
            "INSERT INTO memory_revisions (workspace_id, key, revision, content, created_at) VALUES (?, 'status', 1, ?, ?)",
            (ws.id, "PCP 0.4 + NBL 0.1 reference server active. Ready for live agent testing.", now_iso),
        )
        conn.execute("UPDATE workspaces SET version = 1 WHERE id = ?", (ws.id,))
        conn.execute("COMMIT")
        return store._get_workspace_locked(conn, ws.id)
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def seed_nordlicht_v05_workspace(
    store: Storage,
    slug: str = "nordlicht",
    *,
    initial_version: int = 5,
) -> WorkspaceRecord:
    """Seed the synthetic PCP 0.5 Basic Nordlicht v5 workspace (§11.2, cases/fixtures.json)."""
    existing = store.get_workspace_by_slug(slug)
    if existing is not None:
        return existing
    config: dict[str, Any] = {
        "saved_searches": ["STRASSE"],
        "quote_config": {
            "price_note_id": 1,
            "qty_note_id": 2,
            "currency": "EUR",
        },
        "presets": [
            {
                "key": "REVIEW",
                "caption": "Read price, quantity, task and post together",
                "reader_caption": "Price, quantity, task, post",
                "program": "note/read/1/--/note/read/2/--/task/read/3/--/dd/read/1",
                "role": "READ",
                "requires": {"notes": [1, 2], "tasks": [3], "dd": [1]},
            },
            {
                "key": "QUOTE",
                "caption": "Read both quote sources in one request",
                "program": "note/read/1/--/note/read/2",
                "role": "READ",
                "requires": {"notes": [1, 2]},
            },
            {
                "key": "SEARCH",
                "caption": "Find STRASSE in the notes",
                "reader_caption": "Find STRASSE",
                "program": "note/search/STRASSE",
                "role": "READ",
                "requires": {"complete": True},
            },
            {
                "key": "STATUS",
                "caption": "Read status revision",
                "program": "mem/read/status",
                "role": "READ",
                "requires": {"memory": ["status"]},
            },
        ],
    }
    ws = store.create_workspace(
        slug=slug,
        name="Nordlicht",
        project="Nordlicht",
        initial_version=0,
        config=config,
    )
    now_iso = epoch_to_iso(store.clock())
    conn = store._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        notes_data = [
            "EUR 16 each, previously EUR 14",
            "500 copies confirmed",
            "Straße der Forschung",
        ]
        for text in notes_data:
            nid = store._allocate_id(conn, ws.id, "note")
            conn.execute(
                "INSERT INTO notes (workspace_id, id, content, revision, deleted, created_at, updated_at) VALUES (?, ?, ?, 1, 0, ?, ?)",
                (ws.id, nid, text, now_iso, now_iso),
            )
        tasks_data = [
            ("Set quantity", "DONE", "normal", None),
            ("Collect evidence", "DONE", "normal", None),
            ("Review the quote", "OPEN", "normal", None),
        ]
        for title, status, prio, due in tasks_data:
            tid = store._allocate_id(conn, ws.id, "task")
            completed = now_iso if status == "DONE" else None
            conn.execute(
                """
                INSERT INTO tasks (
                    workspace_id, id, title, status, prio, due,
                    ref_type, ref_id, revision, deleted, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 1, 0, ?, ?)
                """,
                (ws.id, tid, title, status, prio, due, now_iso, completed),
            )
        did = store._allocate_id(conn, ws.id, "dd")
        conn.execute(
            """
            INSERT INTO board_posts (
                workspace_id, id, content, status, parent_id, ref_type, ref_id, deleted, created_at
            ) VALUES (?, ?, ?, 'OPEN', NULL, NULL, NULL, 0, ?)
            """,
            (ws.id, did, "Verify the new quote", now_iso),
        )
        conn.execute(
            "INSERT INTO memory_revisions (workspace_id, key, revision, content, created_at) VALUES (?, 'status', 1, ?, ?)",
            (ws.id, "Quote awaiting review", now_iso),
        )
        conn.execute(
            "UPDATE workspaces SET version = ? WHERE id = ?",
            (initial_version, ws.id),
        )
        conn.execute("COMMIT")
        return store._get_workspace_locked(conn, ws.id)
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
