from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dronefly.core.controllers.workspace_controller import WorkspaceController
from dronefly.core.workspace.db import connect_sqlite, initialize_schema
from dronefly.core.workspace.red_json_importer import (
    build_from_red_settings_json,
    resolve_red_inat_settings_path,
)
from dronefly.core.workspace.toml_builder import WorkspaceBundle, build_from_toml
from dronefly.core.workspace.toml_exporter import export_workspace_to_toml

ImportFormat = Literal["toml", "red"]


@dataclass(frozen=True)
class ImportOptions:
    source: str
    db_path: Path
    source_format: ImportFormat = "toml"
    red_config_path: Path | None = None
    force: bool = False


@dataclass(frozen=True)
class ExportOptions:
    out_path: Path
    db_path: Path
    force: bool = False
    root_scope_key: tuple[str, str] = ("workspace", "global")


def parse_import_args(raw_args: tuple[str, ...]) -> ImportOptions:
    """Parse arguments for `dronefly import <source> [--format toml|red] [--red-config PATH] [--db PATH] [--force]`."""  # noqa: E501
    source: str | None = None
    db_path = Path("dronefly.db")
    source_format: ImportFormat = "toml"
    red_config_path: Path | None = None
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
        elif arg == "--format":
            if idx + 1 >= len(raw_args):
                raise ValueError("--format requires 'toml' or 'red'.")
            fmt = raw_args[idx + 1]
            if fmt not in ("toml", "red"):
                raise ValueError(
                    f"Unsupported import format: {fmt!r} (expected 'toml' or 'red')."
                )
            source_format = fmt  # type: ignore[assignment]
            idx += 2
        elif arg == "--red-config":
            if idx + 1 >= len(raw_args):
                raise ValueError("--red-config requires a file path.")
            red_config_path = Path(raw_args[idx + 1])
            idx += 2
        elif arg.startswith("-"):
            raise ValueError(f"Unknown import option: {arg}")
        else:
            if source is not None:
                raise ValueError(f"Unexpected extra argument: {arg}")
            source = arg
            idx += 1

    if source is None:
        raise ValueError(
            (
                "Usage: dronefly import <source> [--format toml|red] "
                "[--red-config PATH] [--db PATH] [--force]"
            ),
        )

    return ImportOptions(
        source=source,
        db_path=db_path,
        source_format=source_format,
        red_config_path=red_config_path,
        force=force,
    )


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


def _load_bundle(opts: ImportOptions) -> tuple[WorkspaceBundle, str]:
    """Load a WorkspaceBundle and return `(bundle, source_label)`."""
    if opts.source_format == "toml":
        toml_path = Path(opts.source)
        if not toml_path.is_file():
            raise FileNotFoundError(f"TOML file not found: {toml_path}")
        return build_from_toml(toml_path), str(toml_path)

    settings_path = resolve_red_inat_settings_path(
        opts.source,
        red_config_path=opts.red_config_path,
    )
    return (
        build_from_red_settings_json(settings_path),
        f"red:{opts.source} ({settings_path})",
    )


async def run_import(raw_args: tuple[str, ...]) -> str:
    """Import workspace state from TOML or a Red INatCog JSON instance into SQLite."""
    opts = parse_import_args(raw_args)
    bundle, source_label = _load_bundle(opts)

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
        f"Imported {source_label} into {opts.db_path} "
        f"({len(bundle.scopes)} scopes, {len(bundle.settings)} settings, "
        f"{len(bundle.aliases)} aliases)"
    )


async def run_export(raw_args: tuple[str, ...]) -> str:
    """Export workspace state from a SQLite database to a TOML file."""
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
