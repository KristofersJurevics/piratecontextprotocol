"""Per-capability entry layout. A layout chooses evidence, never authority."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pcp.nbl.compiler import NAME_RE

COLLECTIONS = ("notes", "tasks", "board", "memory")


@dataclass(frozen=True)
class Section:
    name: Literal["notes", "tasks", "board", "memory"]
    mode: Literal["latest", "open", "pick"] = "latest"
    count: int = 5
    ids: tuple[str, ...] = ()

    def __post_init__(self):
        if self.name not in COLLECTIONS or self.mode not in ("latest", "open", "pick"):
            raise ValueError("Unknown landing page section.")
        if self.mode == "open" and self.name not in ("tasks", "board"):
            raise ValueError("Only tasks and board posts have open items.")
        if not 1 <= self.count <= 25 or len(self.ids) > 25 or len(set(self.ids)) != len(self.ids):
            raise ValueError("Choose up to 25 different records per section.")
        if self.mode == "pick" and not self.ids:
            raise ValueError(f"Pick at least one record in {self.name} or remove the section.")
        for key in self.ids:
            if self.name == "memory":
                if not NAME_RE.fullmatch(key):
                    raise ValueError("Invalid memory key.")
            elif not re.fullmatch(r"[1-9][0-9]{0,18}", key) or int(key) >= 2**63:
                raise ValueError("Invalid object ID.")


@dataclass(frozen=True)
class Landing:
    sections: tuple[Section, ...]
    title: str = ""
    brief: str = ""
    quote: bool = False
    searches: bool = False
    priority: tuple[str, ...] = ()

    def __post_init__(self):
        if len(set(s.name for s in self.sections)) != len(self.sections):
            raise ValueError("Each section can appear once.")
        if not self.sections and not self.brief.strip():
            raise ValueError("Add a brief or choose some workspace content.")
        if len(self.title) > 80 or not self.title.isprintable():
            raise ValueError("Keep the title on one line, up to 80 characters.")
        if len(self.brief) > 1500 or any(ord(c) < 32 and c not in "\n\t" for c in self.brief):
            raise ValueError("Use up to 1,500 characters for the brief.")
        if len(self.priority) > 3 or len(set(self.priority)) != len(self.priority):
            raise ValueError("Choose up to three distinct next actions.")
        if not all(re.fullmatch(r"[A-Z][A-Z_0-9]{0,47}", key) for key in self.priority):
            raise ValueError("Invalid next action.")

    @classmethod
    def from_dict(cls, data: dict) -> Landing:
        sections = tuple(Section(**(s | {"ids": tuple(s.get("ids", ()))})) for s in data["sections"])
        return cls(**(data | {"sections": sections, "priority": tuple(data.get("priority", ()))}))

    def section(self, name: str) -> Section | None:
        return next((s for s in self.sections if s.name == name), None)
