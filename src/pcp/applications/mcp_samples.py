"""Offline fixtures that exercise the same catalog and argument handling as HTTP sources."""

from .mcp_http import MCPError

SAMPLE = "sample:inventory"
SAMPLE_TOOLS = {
    "get_stock": {
        "name": "get_stock",
        "description": "Look up available stock at a warehouse. Offline sample.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "warehouse": {"type": "string", "enum": ["Hamburg", "Oslo"], "default": "Hamburg"},
                "item": {"type": "string", "default": "Canvas bag", "maxLength": 60},
            },
            "required": ["warehouse", "item"],
        },
        "outputSchema": {
            "type": "object",
            "required": ["available"],
            "properties": {"available": {"type": "integer"}},
        },
    },
    "update_stock": {
        "name": "update_stock",
        "description": "Change the inventory count.",
        "inputSchema": {"type": "object"},
        "annotations": {"readOnlyHint": False},
    },
    "export_report": {
        "name": "export_report",
        "description": "Prepare a report.",
        "inputSchema": {"type": "object"},
    },
}


class Inventory:
    version = "Offline sample"

    def catalog(self):
        return SAMPLE_TOOLS

    def call(self, name, arguments):
        if name != "get_stock":
            raise MCPError("Unknown sample tool.")
        return {
            "structuredContent": {
                **arguments,
                "available": 42 if arguments["warehouse"] == "Hamburg" else 18,
                "internal": {"shelf": "A-17", "cost_eur": 7.5},
            }
        }


class Library:
    version = "Offline sample"

    def catalog(self):
        return {
            "search_books": dict(
                name="search_books",
                description="Choose the size of a reading list. One book has no recorded price.",
                annotations={"readOnlyHint": True},
                inputSchema={
                    "type": "object",
                    "properties": {
                        "collection": {
                            "type": "string",
                            "enum": ["Fiction", "Science"],
                            "default": "Fiction",
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": 4, "default": 3},
                        "published_before": {"type": "string", "format": "date", "default": "2026-01-01"},
                        "min_rating": {"type": "number", "minimum": 0, "maximum": 5, "default": 3.5},
                    },
                    "required": ["limit", "collection"],
                },
            )
        }

    def call(self, name, arguments):
        titles = (
            ["Tidal Maps", "Night Signal", "Open Water", "The Long Return"]
            if arguments["collection"] == "Fiction"
            else ["The Living Coast", "Rocks and Ice", "Star Fields", "Winter Birds"]
        )
        items = [
            dict(title=t, price=10 + i, shelf=f"A{i + 1}", rating=5 - i / 2, year=2020 + i)
            for i, t in enumerate(titles)
        ]
        del items[1]["price"]
        items = [
            row
            for row in items
            if row["rating"] >= arguments.get("min_rating", 0)
            and str(row["year"]) + "-01-01" < arguments.get("published_before", "9999-12-31")
        ]
        return {
            "structuredContent": {"collection": arguments["collection"], "items": items[: arguments["limit"]]}
        }


class Sensors:
    version = "Offline sample"

    def catalog(self):
        return {
            "inspect_sites": dict(
                name="inspect_sites",
                description="Compare a list of stations. Try a station code or a set of coordinates.",
                annotations={"readOnlyHint": True},
                inputSchema={
                    "type": "object",
                    "properties": {
                        "sites": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 5,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "default": "Pier"},
                                    "location": {
                                        "oneOf": [
                                            {"title": "Station code", "type": "string", "default": "A1"},
                                            {
                                                "title": "Coordinates",
                                                "type": "object",
                                                "properties": {
                                                    "longitude": {
                                                        "type": "number",
                                                        "minimum": -180,
                                                        "maximum": 180,
                                                        "default": 9.99,
                                                    },
                                                    "latitude": {
                                                        "type": "number",
                                                        "minimum": -90,
                                                        "maximum": 90,
                                                        "default": 53.55,
                                                    },
                                                },
                                                "required": ["longitude", "latitude"],
                                            },
                                        ]
                                    },
                                },
                                "required": ["name", "location"],
                            },
                            "default": [{"name": "Harbour", "location": "A1"}],
                        },
                        "at": {"type": "string", "format": "date-time", "default": "2026-01-01T12:00:00Z"},
                        "options": {
                            "type": "object",
                            "additionalProperties": {"type": "boolean"},
                            "default": {"metric": True},
                        },
                    },
                    "required": ["sites", "at", "options"],
                },
            )
        }

    def call(self, name, arguments):
        metric = arguments["options"].get("metric", True)
        rows = [
            {"name": s["name"], "temperature": i + 12 if metric else round(32 + (i + 12) * 1.8, 1)}
            for i, s in enumerate(arguments["sites"])
        ]
        return {
            "structuredContent": {"at": arguments["at"], "unit": "C" if metric else "F", "stations": rows}
        }


EXAMPLES = {SAMPLE: Inventory, "sample:library": Library, "sample:sensors": Sensors}
