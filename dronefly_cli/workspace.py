"""Workspace selection for the CLI session.

`dronefly init --with-db` writes a schema v5 `workspace.db` and a `workspace.toml`.
When the database exists the CLI reads both, exactly as the bot does: SQLite first
with the TOML as the read-only overlay. Without it the CLI falls back to the
read-only TOML model (`load_workspace()`, the legacy `config.toml` layout) and the
commands that store state - `user add`, `user remove`, `user list` - say how to
create a database instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from dronefly.core.constants import WORKSPACE_DB_PATH, WORKSPACE_TOML_PATH
from dronefly.core.models import load_workspace
from dronefly.core.models.workspace import CoreConfigWorkspace, LayeredWorkspace

Workspace = Union[LayeredWorkspace, CoreConfigWorkspace]

#: The local user key used when the workspace configures no default user.
DEFAULT_USER_KEY = "1"


def open_workspace(
    *,
    db_path: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Workspace:
    """Open the CLI's workspace, preferring the SQLite database when it exists."""
    db = WORKSPACE_DB_PATH if db_path is None else Path(db_path)
    toml = WORKSPACE_TOML_PATH if config_path is None else Path(config_path)
    if db.is_file():
        return LayeredWorkspace.from_paths(db, config_path=toml)
    return load_workspace()


async def resolve_default_user_key(workspace: Workspace) -> Union[str, int]:
    """Return the workspace's default user key (`me`), falling back to `1`."""
    default_user_ref = await workspace.default_user_ref()
    return DEFAULT_USER_KEY if default_user_ref is None else default_user_ref


def close_workspace(workspace: Workspace) -> None:
    """Close the workspace's database connection, if it owns one."""
    close = getattr(workspace, "close", None)
    if callable(close):
        close()
