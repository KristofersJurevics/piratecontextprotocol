"""Native implementation of the application interface."""

from pcp.applications.workspace.catalog import WORKSPACE_MANIFEST
from pcp.applications.workspace.operations import execute
from pcp.nbl.registry import STANDARD_REGISTRY


class Workspace:
    id = WORKSPACE_MANIFEST["id"]
    name = WORKSPACE_MANIFEST["name"]
    version = WORKSPACE_MANIFEST["version"]
    registry = STANDARD_REGISTRY
    execute = staticmethod(execute)

    @property
    def pages(self):
        from pcp.applications.workspace import pages

        return pages


WORKSPACE = Workspace()
