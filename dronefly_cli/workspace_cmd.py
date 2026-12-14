from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dronefly.core.controllers.workspace_controller import WorkspaceController
from dronefly.core.workspace.db import connect_sqlite, initialize_schema
from dronefly.core.workspace.toml_builder import WorkspaceBundle, build_from_toml
from dronefly.core.workspace.toml_exporter import export_workspace_to_toml


@dataclass(frozen=True)
class ImportOptions:
    toml_path: Path
    db_path: Path
    force: bool = False


@dataclass(frozen=True)
class ExportOptions:
    out_path: Path
    db_path: Path
    force: bool = False
    root_scope_key: tuple[str, str] = ("workspace", "global")


def parse_import_args(raw_args: tuple[str, ...]) -> ImportOptions:
    """Parse arguments for `dronefly import <path.toml> [--db PATH] [--force]`."""
    toml_path: Path | None = None
    db_path = Path("dronefly.db")
    force = False

    idx = 0
    while idx < len(raw_args):
        arg = raw_args[idx]
        if arg == "--force":
            force = True
            idx += 1
        elif arg == "--db":
            if idx + 1 >= len(raw_args):
                raise ValueError("--db requires a file path.")
            db_path = Path(raw_args[idx + 1])
            idx += 2
        elif arg.startswith("-"):
            raise ValueError(f"Unknown import option: {arg}")
        else:
            if toml_path is not None:
                raise ValueError(f"Unexpected extra argument: {arg}")
            toml_path = Path(arg)
            idx += 1

    if toml_path is None:
        raise ValueError("Usage: dronefly import <path.toml> [--db PATH] [--force]")

    return ImportOptions(toml_path=toml_path, db_path=db_path, force=force)


def parse_export_args(raw_args: tuple[str, ...]) -> ExportOptions:
    """Parse arguments for `dronefly export <output.toml> [--db PATH] [--force]`."""
    out_path: Path | None = None
    db_path = Path("dronefly.db")
    force = False

    idx = 0
    while idx < len(raw_args):
        arg = raw_args[idx]
        if arg == "--force":
            force = True
            idx += 1
        elif arg == "--db":
            if idx + 1 >= len(raw_args):
                raise ValueError("--db requires a file path.")
            db_path = Path(raw_args[idx + 1])
            idx += 2
        elif arg.startswith("-"):
            raise ValueError(f"Unknown export option: {arg}")
        else:
            if out_path is not None:
                raise ValueError(f"Unexpected extra argument: {arg}")
            out_path = Path(arg)
            idx += 1

    if out_path is None:
        raise ValueError("Usage: dronefly export <output.toml> [--db PATH] [--force]")

    return ExportOptions(out_path=out_path, db_path=db_path, force=force)


async def run_import(raw_args: tuple[str, ...]) -> str:
    """Import a workspace TOML tree into a Schema v5 SQLite database."""
    opts = parse_import_args(raw_args)
    if not opts.toml_path.is_file():
        raise FileNotFoundError(f"TOML file not found: {opts.toml_path}")

    bundle: WorkspaceBundle = build_from_toml(opts.toml_path)

    opts.db_path.parent.mkdir(parents=True, exist_ok=True)
    if opts.db_path.exists() and opts.force:
        opts.db_path.unlink()

    conn = connect_sqlite(str(opts.db_path))
    initialize_schema(conn)
    ctrl = WorkspaceController(conn)
    try:
        await ctrl.apply_bundle(bundle)
    finally:
        ctrl.close()

    return (
        f"Imported {opts.toml_path} into {opts.db_path} "
        f"({len(bundle.scopes)} scopes, "
        f"{len(bundle.settings)} settings, "
        f"{len(bundle.aliases)} aliases)"
    )


async def run_export(raw_args: tuple[str, ...]) -> str:
    """Export workspace state from a Schema v5 SQLite database to a TOML file."""
    opts = parse_export_args(raw_args)
    if not opts.db_path.is_file():
        raise FileNotFoundError(f"Database not found: {opts.db_path}")
    if opts.out_path.exists() and not opts.force:
        raise FileExistsError(
            f"Output file already exists at {opts.out_path}. Use --force to overwrite."
        )

    conn = connect_sqlite(str(opts.db_path))
    try:
        initialize_schema(conn)
        written = export_workspace_to_toml(
            conn,
            opts.out_path,
            root_scope_key=opts.root_scope_key,
        )
    finally:
        conn.close()

    return f"Exported {opts.db_path} to {written}"
