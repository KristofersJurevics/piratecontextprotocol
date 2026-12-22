"""Owner-only bridge from the catalog to the ordinary PCP application installer."""

from __future__ import annotations

import asyncio
import secrets
from datetime import datetime, timezone

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pcp.applications.anything import inspect_fields, select_field
from pcp.applications.mcp import MCPError, capture, digest, discover
from pcp.applications.snapshot import MAX_FIELDS, Snapshot


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    url: str = Field(max_length=2048)
    token: str = Field(default="", max_length=4096, repr=False)


class Run(Source):
    review: str
    name: str
    arguments: dict
    confirmed: bool


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    capture: str
    name: str
    id: str
    fields: dict[str, int] = Field(min_length=1, max_length=MAX_FIELDS)


class Drafts:
    """Short-lived server-side review IDs and exact values. Scoped to one owner listener."""

    def __init__(self):
        self.items = {}

    def add(self, value):
        if len(self.items) >= 16:
            self.remove(next(iter(self.items)))
        key = secrets.token_urlsafe(24)
        timer = asyncio.get_running_loop().call_later(600, self.remove, key)
        self.items[key] = (value, timer)
        return key

    def remove(self, key):
        row = self.items.pop(key, None)
        if row:
            row[1].cancel()
            return row[0]
        return None

    def get(self, key):
        if key not in self.items:
            raise MCPError("This preview expired or was used. Start with Discover tools.")
        return self.items[key][0]


def add_mcp_routes(api, store, owner_form):
    installing = set()
    reviews = Drafts()
    captures = Drafts()

    @api.post("/apps/mcp")
    async def mcp(request: Request):
        data = await owner_form(request)
        action = data.get("action")
        draft = data.get("draft", "")
        try:
            if action == "discover":
                cfg = Source.model_validate_json(draft)
                catalog, revisions = await asyncio.wait_for(
                    asyncio.to_thread(discover, cfg.url, cfg.token), 15
                )
                review = reviews.add((digest([cfg.url, cfg.token]), revisions))
                return dict(**catalog, review=review)
            if action == "capture":
                run = Run.model_validate_json(draft)
                source, revisions = reviews.get(run.review)
                if (
                    source != digest([run.url, run.token])
                    or run.name not in revisions
                    or run.confirmed is not True
                ):
                    raise MCPError("Review this server and choose an eligible tool first.")
                # Consume the review before any network I/O, including concurrent submissions.
                reviews.remove(run.review)
                result = await asyncio.wait_for(
                    asyncio.to_thread(
                        capture, run.url, run.token, run.name, run.arguments, revisions[run.name]
                    ),
                    15,
                )
                observed = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                available = inspect_fields(result, limit=MAX_FIELDS + 1) if result not in ([], {}) else []
                # An unusually long parent key must not be repeated in thousands of preview rows.
                if sum(len(k) for f in available for k in f["path"] if isinstance(k, str)) > 1024 * 1024:
                    raise MCPError("The field names are too large. Try a narrower filter.")
                fields = [
                    dict(path=f["path"], value=select_field(result, f["path"]))
                    for f in available[:MAX_FIELDS]
                ]
                # Every displayed value must round-trip exactly through the browser.
                if any(type(f["value"]) is int and abs(f["value"]) > 2**53 - 1 for f in fields):
                    raise MCPError(
                        "A result exceeds the browser's exact integer range. Return large IDs as text."
                    )
                key = captures.add((observed, fields)) if fields else None
                # Another deliberate read needs its own review. The previous request cannot be replayed.
                return dict(
                    capture=key,
                    observed=observed,
                    fields=fields,
                    truncated=len(available) > MAX_FIELDS,
                    review=reviews.add((source, revisions)),
                )
            if action == "install":
                mapping = Mapping.model_validate_json(draft)
                observed, fields = captures.get(mapping.capture)
                if any(index < 0 or index >= len(fields) for index in mapping.fields.values()):
                    raise MCPError("Select fields from the reviewed snapshot.")
                snapshot = Snapshot(
                    id=mapping.id,
                    name=mapping.name,
                    observed=observed,
                    fields={k: fields[i]["value"] for k, i in mapping.fields.items()},
                )
                if mapping.capture in installing:
                    raise MCPError("This snapshot is already being saved.")
                installing.add(mapping.capture)
                try:
                    app = await asyncio.to_thread(store.applications.install_snapshot, snapshot)
                except ValidationError:
                    raise
                except ValueError as exc:
                    raise MCPError(str(exc)) from None
                finally:
                    installing.discard(mapping.capture)
                captures.remove(mapping.capture)
                return {"id": app.id}
            if action == "discard":
                captures.remove(draft)
                reviews.remove(draft)
                return {"ok": True}
            raise MCPError("Choose a supported action.")
        except MCPError as exc:
            raise HTTPException(422, str(exc)) from None
        except ValidationError:
            raise HTTPException(422, "Check the MCP connection, selected fields and confirmation.") from None
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError, OSError):
            raise HTTPException(422, "Could not complete the MCP request. No automatic retry.") from None
