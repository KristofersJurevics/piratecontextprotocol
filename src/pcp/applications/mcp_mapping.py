"""Owner input bindings and scalar-only projections of repeated results."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .mcp_http import MCPError
from .mcp_schema import MAX_INT


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["fixed", "default", "agent", "hidden"]
    value: object = None

    def saved(self):
        if self.mode == "default" and "value" not in self.model_fields_set:
            raise MCPError("Provide a value for every default.")
        if self.mode in ("agent", "hidden"):
            if "value" in self.model_fields_set:
                raise MCPError("Keep test inputs and hidden values out of the saved mapping.")
            return {"mode": self.mode}
        return self.model_dump(exclude_unset=True)


def resolve(bindings, external, private):
    """Apply the same rules to a simulated caller as to a reviewed owner preview."""
    args = {}
    if (set(external) | set(private)) - bindings.keys():
        raise MCPError("Unknown input.")
    for name, binding in bindings.items():
        rule = binding.saved()
        if name in private and binding.mode != "hidden":
            raise MCPError("Only hidden parameters can receive private inputs.")
        if name in external and binding.mode not in ("agent", "default"):
            raise MCPError("A fixed or hidden parameter cannot be overridden.")
        if name in private:
            args[name] = private[name]
        elif name in external:
            args[name] = external[name]
        elif "value" in rule:
            args[name] = rule["value"]
    return args


def columns(data, fields):
    """None is an array wildcard. Keys are always literal strings, including '*' and dotted keys."""
    paths = dict.fromkeys(
        tuple(None if type(k) is int else k for k in f["path"])
        for f in fields
        if any(type(k) is int for k in f["path"])
    )
    out = []
    budget = 100_000

    def project(node, path):
        nonlocal budget
        budget -= 1
        if budget < 0:
            raise OverflowError
        if not path:
            if isinstance(node, (dict, list)):
                raise ValueError
            if type(node) is int and abs(node) > MAX_INT:
                raise ValueError
            return node
        key = path[0]
        if node is None:
            return None
        if key is None:
            if not isinstance(node, list):
                raise ValueError
            return [project(item, path[1:]) for item in node]
        if not isinstance(node, dict):
            raise ValueError
        return project(node.get(key), path[1:])

    for path in paths:
        try:
            values = project(data, path)
        except ValueError:
            # Heterogeneous results never turn an approved scalar into a whole record.
            continue
        except OverflowError:
            return out, True
        out.append({"path": list(path), "value": values})
    return out, False


class Profiles:
    """One local, revision-bound recipe per source and tool. Never store credentials or output data."""

    def __init__(self, root: Path):
        self.folder = root / ".mappings"

    def read(self, key, revision):
        path = self.folder / (key + ".json")
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_bytes())
            if record["revision"] == revision:
                return record["profile"]
        except (ValueError, TypeError, KeyError, OSError):
            pass
        return {"stale": True}

    def delete(self, key):
        (self.folder / (key + ".json")).unlink(missing_ok=True)

    def save(self, key, revision, profile):
        raw = json.dumps(
            dict(revision=revision, profile=profile), ensure_ascii=False, allow_nan=False
        ).encode()
        if len(raw) > 131072:
            raise MCPError("Select fewer fields or smaller fixed inputs to save this mapping.")
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            source = Path(tmp) / "mapping"
            source.write_bytes(raw)
            source.chmod(0o600)
            os.replace(source, self.folder / (key + ".json"))
