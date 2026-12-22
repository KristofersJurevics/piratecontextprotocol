"""The built-in catalog is also the standalone NBL Standard Library."""

from pathlib import Path

import yaml

WORKSPACE_MANIFEST = yaml.safe_load(Path(__file__).with_name("manifest.yaml").read_text("utf-8"))
