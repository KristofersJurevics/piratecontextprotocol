"""An installed read-only projection. No client, source or credential is retained."""

import json

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from .manifest import identifier, parse_manifest
from .runtime import LocalApplication

MAX_FIELDS = 2048


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    id: str
    name: str = Field(min_length=1, max_length=80)
    observed: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    fields: dict[str, JsonValue] = Field(min_length=1, max_length=MAX_FIELDS)

    @field_validator("fields")
    @classmethod
    def scalar_values(cls, fields):
        def safe(value):
            if isinstance(value, dict):
                return False
            return not isinstance(value, list) or all(safe(item) for item in value)

        if not all(safe(value) for value in fields.values()):
            raise ValueError("Choose individual fields or scalar columns.")
        return fields

    def declaration(self):
        op = identifier(self.id) + "/read"
        if len(self.model_dump_json().encode()) > 32768:
            raise ValueError("Select fewer fields. The saved snapshot is limited to 32 KiB.")
        return json.dumps(
            {
                "id": self.id,
                "name": self.name,
                "version": "1.0",
                "pcp": "0.5",
                "operations": [
                    {
                        "name": op,
                        "effect": "READ",
                        "handler": "read",
                        "summary": "Read the fixed snapshot captured at " + self.observed,
                    }
                ],
                "landing_page": {
                    "operation": op,
                    "title": f"{self.name} · Snapshot {self.observed}",
                    "fields": list(self.fields),
                },
            },
            ensure_ascii=False,
        )

    def application(self, installation):
        manifest = parse_manifest(self.declaration())

        def read():
            return dict(self.fields)

        return LocalApplication(manifest, installation, {"read": read})
