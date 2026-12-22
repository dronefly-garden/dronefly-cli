from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import attrs
from pyinaturalist import iNatClient

from dronefly.core.constants import WORKSPACE_DB_PATH, WORKSPACE_TOML_PATH
from dronefly.core.controllers.workspace_controller import WorkspaceController
from dronefly.core.workspace.db import connect_sqlite, initialize_schema


@attrs.define(frozen=True)
class InitOptions:
    user: Optional[str] = None
    inat_user_id: Optional[int] = None
    inat_place_id: Optional[int] = None
    config_path: Path = WORKSPACE_TOML_PATH
    db_path: Path = WORKSPACE_DB_PATH
    init_db: Optional[bool] = None
    non_interactive: bool = False
    force: bool = False


def parse_init_args(args: tuple[str, ...]) -> InitOptions:
    """Parse CLI options for `dronefly init`."""
    user: Optional[str] = None
    inat_user_id: Optional[int] = None
    inat_place_id: Optional[int] = None
    config_path = WORKSPACE_TOML_PATH
    db_path = WORKSPACE_DB_PATH
    init_db: Optional[bool] = None
    non_interactive = False
    force = False

    i = 0
    while i < len(args):
        flag = args[i]
        if flag in ("--user", "-u") and i + 1 < len(args):
            user = args[i + 1]
            i += 2
        elif flag == "--inat-user-id" and i + 1 < len(args):
            inat_user_id = int(args[i + 1])
            i += 2
        elif flag in ("--inat-place", "--inat-place-id", "-p") and i + 1 < len(args):
            inat_place_id = int(args[i + 1])
            i += 2
        elif flag == "--config" and i + 1 < len(args):
            config_path = Path(args[i + 1]).expanduser()
            i += 2
        elif flag == "--db" and i + 1 < len(args):
            db_path = Path(args[i + 1]).expanduser()
            i += 2
        elif flag == "--with-db":
            init_db = True
            i += 1
        elif flag == "--no-db":
            init_db = False
            i += 1
        elif flag == "--non-interactive":
            non_interactive = True
            i += 1
        elif flag in ("--force", "-f"):
            force = True
            i += 1
        else:
            raise ValueError(f"Unknown or incomplete init option: {flag}")

    return InitOptions(
        user=user,
        inat_user_id=inat_user_id,
        inat_place_id=inat_place_id,
        config_path=config_path,
        db_path=db_path,
        init_db=init_db,
        non_interactive=non_interactive,
        force=force,
    )


def render_initial_config_toml(
    *,
    resolved_from_username: Optional[str] = None,
    inat_user_id: Optional[int] = None,
    inat_place_id: Optional[int] = None,
) -> str:
    """Render a starter workspace.toml using numeric IDs rather than usernames."""
    lines: list[str] = [
        "# Dronefly workspace configuration",
        "# SQLite takes precedence over values here when both are present.",
        "",
        "[defaults]",
        'default_user = 1 # "me"',
        "# inat_place_id = 97394 # North America",
        "",
        "[cli]",
        "per_page = 20",
        "# inat_place_id = 6712 # Canada",
        "",
        "[user.1]",
    ]
    if inat_user_id is not None:
        if resolved_from_username:
            lines.append(
                f"inat_user_id = {inat_user_id}  # resolved from username "
                f"'{resolved_from_username}'"
            )
        else:
            lines.append(f"inat_user_id = {inat_user_id}")
    else:
        lines.append("# inat_user_id = 123456")
    if inat_place_id is not None:
        lines.append(f"inat_place_id = {inat_place_id}")
    else:
        lines.append("# inat_place_id = 6853 # Nova Scotia")

    lines.extend(
        [
            '# lang = "en"',
            "# known_all = false",
        ]
    )

    lines.extend(
        [
            "",
            "[aliases.place]",
            "can = 6712 # Canada (Country)",
            "usa = 1 # United States (Country)",
            "# ns = 6853 # Nova Scotia, CA (Province)",
            "# ny = 48 # New York, US (State)",
            "",
            "# [aliases.project]",
            "# cnccan25 = 226008",
            "# cnchfx25 = 220458",
            "",
            "# [workspace.1]",
            '# _label = "Halifax iNat Community"',
            '# member_event = 1 # "ever" (local event id; see inat_project_id',
            "# in the [workspace.1.event.1] section below)",
            "",
            "# [workspace.1.defaults]",
            "# inat_place_id = 27573 # Halifax, CA, NS (County)",
            "",
            "# [workspace.1.aliases.place]",
            "# ns = 6853 # Nova Scotia, CA (Province)",
            "# hfx = 27573 # Halifax, CA, NS (County)",
            "# blufftrail = 130864 # The Bluff Wilderness Hiking Trail, NS, CA (Open Space)",
            "",
            "# [workspace.1.aliases.project]",
            "# hfx = 29487 # Halifax Regional Municipality (HRM) observations",
            "# blufftrail = 42639 # The Bluff Wilderness Hiking Trail",
            "",
            "# [workspace.1.event.1]",
            '# alias = "ever"',
            "# inat_project_id = 29487",
            "# main = true",
            '# emoji = [ "\U0001f986" ]',
            '# role = ""',
            "# teams = []",
            "",
        ]
    )
    return "\n".join(lines)


async def seed_initial_database(
    db_path: Path,
    *,
    inat_user_id: Optional[int],
    inat_place_id: Optional[int],
    force: bool = False,
) -> Path:
    """Create a Schema v5 SQLite DB with primary user/default place and empty remaining tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists() and force:
        db_path.unlink()
    conn = connect_sqlite(str(db_path))
    initialize_schema(conn)
    ctrl = WorkspaceController(conn)
    try:
        # Match the [user.1] section / default_user = 1 in the generated TOML
        primary_user_scope = ("user", "1")
        if inat_user_id is not None or inat_place_id is not None:
            await ctrl.upsert_user_profile(
                primary_user_scope,
                inat_user_id=inat_user_id,
                inat_place_id=inat_place_id,
            )
        if inat_place_id is not None:
            await ctrl.set_setting(primary_user_scope, "inat_place_id", inat_place_id)
        # default_user is a scope reference; store it as ["user", "1"] so it
        # round-trips back to `default_user = 1` in TOML
        await ctrl.set_setting(("workspace", "global"), "default_user", ["user", "1"])
    finally:
        ctrl.close()
    return db_path


def prompt_missing_options(opts: InitOptions) -> InitOptions:
    """Fill missing values via guided prompts unless --non-interactive is set."""
    if opts.non_interactive:
        return opts

    user = opts.user
    inat_user_id = opts.inat_user_id
    inat_place_id = opts.inat_place_id
    init_db = opts.init_db

    if not user and inat_user_id is None:
        raw_user = input(
            "Primary iNaturalist username or numeric ID (optional): "
        ).strip()
        if raw_user:
            if raw_user.isdigit():
                inat_user_id = int(raw_user)
            else:
                user = raw_user

    if inat_place_id is None:
        raw_place = input(
            "Default iNaturalist place ID (optional, press Enter to skip): "
        ).strip()
        if raw_place:
            inat_place_id = int(raw_place)

    if init_db is None:
        raw_db = input("Initialize SQLite database now? [y/N]: ").strip().lower()
        init_db = raw_db in ("y", "yes")

    return attrs.evolve(
        opts,
        user=user,
        inat_user_id=inat_user_id,
        inat_place_id=inat_place_id,
        init_db=init_db,
    )


def _lookup_user_id_by_login(login_id: str) -> Optional[int]:
    user = iNatClient().users.from_ids(login_id).one()
    return user.id if user is not None else None


async def resolve_user_input(
    *,
    user: Optional[str],
    inat_user_id: Optional[int],
) -> tuple[Optional[int], Optional[str]]:
    """Return (inat_user_id, resolved_from_username)."""
    if inat_user_id is not None:
        return inat_user_id, None

    if not user:
        return None, None

    cleaned = user.strip().lstrip("@")
    if not cleaned:
        return None, None

    if cleaned.isdigit():
        return int(cleaned), None

    resolved_id = await asyncio.to_thread(_lookup_user_id_by_login, cleaned)
    if resolved_id is None:
        raise ValueError(f"Could not resolve iNaturalist user '{cleaned}'.")
    return resolved_id, cleaned


async def run_init(raw_args: tuple[str, ...]) -> str:
    """Execute `dronefly init` workflow and return a status summary."""
    opts = parse_init_args(raw_args)

    if opts.config_path.exists() and not opts.force:
        raise FileExistsError(
            f"Config already exists at {opts.config_path}. Use --force to overwrite."
        )

    opts = prompt_missing_options(opts)
    inat_user_id, resolved_from_username = await resolve_user_input(
        user=opts.user,
        inat_user_id=opts.inat_user_id,
    )

    opts.config_path.parent.mkdir(parents=True, exist_ok=True)
    toml_text = render_initial_config_toml(
        resolved_from_username=resolved_from_username,
        inat_user_id=inat_user_id,
        inat_place_id=opts.inat_place_id,
    )
    opts.config_path.write_text(toml_text, encoding="utf-8")

    summary_parts = [f"Wrote initial config: {opts.config_path}"]

    if opts.init_db:
        if opts.db_path.exists() and not opts.force:
            raise FileExistsError(
                f"Database already exists at {opts.db_path}. Use --force to overwrite."
            )
        await seed_initial_database(
            opts.db_path,
            inat_user_id=inat_user_id,
            inat_place_id=opts.inat_place_id,
            force=opts.force,
        )
        summary_parts.append(f"Initialized Schema v5 database: {opts.db_path}")

    return "\n".join(summary_parts)
