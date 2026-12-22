"""Shared fixtures and deterministic clock helpers for PCP 0.4 / NBL 0.1 tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.config import Settings
from pcp.nbl.registry import ALL_STANDARD_MODULES, READER_MODULES
from pcp.storage import Storage


class ManualClock:
    def __init__(self, initial: float = 1_797_757_200.0) -> None:  # 2026-12-20T09:00:00Z
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture()
def pcp_env(tmp_path: Path, clock: ManualClock):
    db_path = tmp_path / "pcp_test.db"
    settings = Settings(
        db_path=db_path,
        public_base_origin="https://node.example",
        mount_prefix="/0.4",
        max_url_bytes=2000,
        max_batch_ops=10,
        max_text_bytes=1024,
        confirm_ttl_seconds=60,
        busy_timeout_ms=250,
        preview_guard=True,
        x_robots_tag="noindex, noarchive",
    )
    store = Storage(
        db_path,
        confirm_ttl_seconds=settings.confirm_ttl_seconds,
        busy_timeout_ms=settings.busy_timeout_ms,
        clock=clock,
    )
    ws = store.create_workspace(slug="nordlicht", name="Project Nordlicht", project="Nordlicht")
    rw_cap, rw_grant = store.create_grant(ws.id, label="rw-main", modules=ALL_STANDARD_MODULES)
    rw2_cap, rw2_grant = store.create_grant(ws.id, label="rw-second", modules=ALL_STANDARD_MODULES)
    ro_cap, ro_grant = store.create_grant(ws.id, label="reader-only", modules=READER_MODULES)

    app = create_app(settings=settings, storage=store)
    with TestClient(app) as client:
        yield {
            "client": client,
            "app": app,
            "store": store,
            "settings": settings,
            "clock": clock,
            "ws": ws,
            "rw_cap": rw_cap,
            "rw_grant": rw_grant,
            "rw2_cap": rw2_cap,
            "rw2_grant": rw2_grant,
            "ro_cap": ro_cap,
            "ro_grant": ro_grant,
            "base": f"/0.4/{rw_cap}",
            "base2": f"/0.4/{rw2_cap}",
            "ro_base": f"/0.4/{ro_cap}",
        }
