from __future__ import annotations

import asyncio
from dataclasses import dataclass
from io import StringIO
import json
from pathlib import Path
import sqlite3
import sys
import tomllib
from types import SimpleNamespace
from typing import Any

import pytest

from rich.console import Console

from dronefly.core.commands.constants import Format
from dronefly.core.models.workspace import CoreConfigWorkspace, LayeredWorkspace
from dronefly.core.parsers.natural import NaturalParser
from dronefly.core.workspace.red_json_importer import (
    build_from_red_settings_json,
    resolve_red_inat_settings_path,
)
from dronefly_cli import init_cmd
from dronefly_cli import main as cli_main
from dronefly_cli import workspace as cli_workspace


@dataclass
class _FakeInitOpts:
    config_path: Path
    db_path: Path
    force: bool = False
    init_db: bool = True
    user: str | None = "benarmstrong"
    inat_user_id: int | None = 424242
    inat_place_id: int | None = 6789


def test_init_writes_config_and_seeds_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    cfg_path = tmp_path / "config.toml"
    db_path = tmp_path / "dronefly.db"

    opts = _FakeInitOpts(config_path=cfg_path, db_path=db_path, init_db=True)
    monkeypatch.setattr(init_cmd, "parse_init_args", lambda _args: opts)
    monkeypatch.setattr(init_cmd, "prompt_missing_options", lambda o: o)

    async def fake_resolve_user(
        user: str | None, inat_user_id: int | None
    ) -> tuple[int, str | None]:
        return (424242, user)

    seeded: list[tuple[Path, int, int | None, bool]] = []

    async def fake_seed_db(
        path: Path,
        *,
        inat_user_id: int,
        inat_place_id: int | None,
        force: bool,
    ) -> None:
        seeded.append((path, inat_user_id, inat_place_id, force))
        path.write_text("", encoding="utf-8")

    monkeypatch.setattr(init_cmd, "resolve_user_input", fake_resolve_user)
    monkeypatch.setattr(
        init_cmd,
        "render_initial_config_toml",
        lambda **kwargs: f"inat_user_id = {kwargs['inat_user_id']}\n",
    )
    monkeypatch.setattr(init_cmd, "seed_initial_database", fake_seed_db)

    monkeypatch.setattr(sys, "argv", ["dronefly", "init"])
    cli_main.main()

    out = capsys.readouterr()
    assert cfg_path.is_file()
    assert "424242" in cfg_path.read_text(encoding="utf-8")
    assert seeded == [(db_path, 424242, 6789, False)]
    assert f"Wrote initial config: {cfg_path}" in out.out
    assert f"Initialized Schema v5 database: {db_path}" in out.out


def test_init_existing_config_without_force_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("existing = true\n", encoding="utf-8")
    db_path = tmp_path / "dronefly.db"

    opts = _FakeInitOpts(config_path=cfg_path, db_path=db_path, force=False)
    monkeypatch.setattr(init_cmd, "parse_init_args", lambda _args: opts)

    monkeypatch.setattr(sys, "argv", ["dronefly", "init"])
    with pytest.raises(SystemExit) as exc_info:
        cli_main.main()

    err = capsys.readouterr()
    assert exc_info.value.code == 2
    assert "Use --force to overwrite." in err.err


def test_run_single_command_sets_per_page_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = SimpleNamespace()
    ctx = SimpleNamespace(per_page=20, workspace=workspace)
    dispatched: list[tuple[Any, str, Any, tuple[str, ...]]] = []

    async def fake_get_context() -> SimpleNamespace:
        return ctx

    class FakeCLICommands:
        def __init__(
            self, *, loop: Any, format: Any, console: Any, workspace: Any
        ) -> None:
            self.loop = loop
            self.format = format
            self.console = console
            self.workspace = workspace

    async def fake_do_command(
        commands: Any, command: str, passed_ctx: Any, *args: str
    ) -> None:
        dispatched.append((commands, command, passed_ctx, args))

    monkeypatch.setattr(cli_main, "get_context", fake_get_context)
    monkeypatch.setattr(cli_main, "CLICommands", FakeCLICommands)
    monkeypatch.setattr(cli_main, "do_command", fake_do_command)

    monkeypatch.setattr(sys, "argv", ["dronefly", "taxon", "show", "95922"])
    cli_main.main()

    assert ctx.per_page == 0
    assert len(dispatched) == 1
    _, cmd_name, passed_ctx, cmd_args = dispatched[0]
    assert cmd_name == "taxon"
    assert passed_ctx is ctx
    assert cmd_args == ("show", "95922")


def test_no_args_starts_command_loop_with_per_page_20(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = SimpleNamespace()
    ctx = SimpleNamespace(per_page=0, workspace=workspace)
    loop_calls: list[Any] = []

    async def fake_get_context() -> SimpleNamespace:
        return ctx

    class FakeCLICommands:
        def __init__(
            self, *, loop: Any, format: Any, console: Any, workspace: Any
        ) -> None:
            self.loop = loop
            self.format = format
            self.console = console
            self.workspace = workspace

    async def fake_start_command_loop(
        commands: Any, passed_ctx: Any, histfile: Any, histfile_size: Any
    ) -> None:
        loop_calls.append((commands, passed_ctx, histfile, histfile_size))

    monkeypatch.setattr(cli_main, "get_context", fake_get_context)
    monkeypatch.setattr(cli_main, "CLICommands", FakeCLICommands)
    monkeypatch.setattr(cli_main, "start_command_loop", fake_start_command_loop)

    monkeypatch.setattr(sys, "argv", ["dronefly"])
    cli_main.main()

    assert ctx.per_page == 20
    assert len(loop_calls) == 1
    assert loop_calls[0][1] is ctx


def test_seed_initial_database_populates_profile_and_setting(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "workspace.db"

    returned = asyncio.run(
        init_cmd.seed_initial_database(
            db_path,
            inat_user_id=424242,
            inat_place_id=6789,
            force=False,
        )
    )

    assert returned == db_path
    assert db_path.is_file()

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        scope_row = conn.execute(
            "SELECT id, namespace, key FROM scopes WHERE namespace = ? AND key = ?",
            ("user", "1"),
        ).fetchone()
        assert scope_row is not None

        profile_row = conn.execute(
            """
            SELECT inat_user_id, inat_place_id
            FROM user_profiles
            WHERE user_scope_id = ?
            """,
            (scope_row["id"],),
        ).fetchone()
        assert profile_row is not None
        assert profile_row["inat_user_id"] == 424242
        assert profile_row["inat_place_id"] == 6789

        setting_row = conn.execute(
            """
            SELECT value_json
            FROM scoped_settings
            WHERE scope_id = ? AND name = ?
            """,
            (scope_row["id"], "inat_place_id"),
        ).fetchone()
        assert setting_row is not None
        assert json.loads(setting_row["value_json"]) == 6789

        alias_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM scoped_aliases"
        ).fetchone()
        assert alias_count is not None
        assert alias_count["cnt"] == 0
    finally:
        conn.close()


def test_seed_initial_database_force_replaces_existing_db(tmp_path: Path) -> None:
    db_path = tmp_path / "workspace.db"

    asyncio.run(
        init_cmd.seed_initial_database(
            db_path,
            inat_user_id=424242,
            inat_place_id=6789,
            force=False,
        )
    )
    asyncio.run(
        init_cmd.seed_initial_database(
            db_path,
            inat_user_id=100001,
            inat_place_id=None,
            force=True,
        )
    )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        profile_row = conn.execute(
            "SELECT inat_user_id, inat_place_id FROM user_profiles LIMIT 1"
        ).fetchone()
        assert profile_row is not None
        assert profile_row["inat_user_id"] == 100001
        assert profile_row["inat_place_id"] is None

        setting_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM scoped_settings WHERE name = 'inat_place_id'"
        ).fetchone()
        assert setting_count is not None
        assert setting_count["cnt"] == 0
    finally:
        conn.close()


def test_help_index_and_command_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    class DummyCLICommands:
        async def sample_cmd(self, ctx: Any) -> str:
            """Run sample task\nMore details."""
            return "ok"

        async def _private_helper(self, ctx: Any) -> None:
            """Should not appear in help."""

    monkeypatch.setattr(cli_main, "CLICommands", DummyCLICommands)
    ctx = SimpleNamespace()

    index_text = asyncio.run(cli_main.help(ctx))
    assert "sample cmd" in index_text
    assert "Run sample task" in index_text
    assert "help" in index_text
    assert "_private helper" not in index_text

    detail_text = asyncio.run(cli_main.help(ctx, "sample", "cmd"))
    assert "Command:     sample cmd" in detail_text
    assert "Run sample task" in detail_text

    missing_text = asyncio.run(cli_main.help(ctx, "does_not_exist"))
    assert missing_text == "No help for: does_not_exist"


def test_cli_help_lists_cli_commands_and_dronefly_commands() -> None:
    help_text = cli_main.format_cli_help()

    assert "CLI Options:" in help_text
    assert "CLI Commands:" in help_text
    assert "init" in help_text
    assert "import <source>" in help_text
    assert "export <out.toml>" in help_text
    assert "Dronefly Commands:" in help_text


def test_help_index_omits_port_neutral_services() -> None:
    """Core's port-neutral services are API for ports, not CLI commands."""
    ctx = SimpleNamespace()

    index_text = asyncio.run(cli_main.help(ctx))
    assert "user add" in index_text
    assert "run user" not in index_text
    assert asyncio.run(cli_main.help(ctx, "run", "user")) == "No help for: run user"


def test_do_command_rejects_port_neutral_service(
    capsys: pytest.CaptureFixture[str],
) -> None:
    commands = object.__new__(cli_main.CLICommands)
    commands.format = Format.markdown
    commands.console = Console(file=StringIO(), force_terminal=False)

    asyncio.run(cli_main.do_command(commands, "run", SimpleNamespace(), "user", "me"))

    err = capsys.readouterr().err
    assert "No such command: run" in err


def test_open_workspace_prefers_the_database(tmp_path: Path) -> None:
    db_path = tmp_path / "workspace.db"
    LayeredWorkspace.from_paths(db_path).close()

    workspace = cli_workspace.open_workspace(
        db_path=db_path, config_path=tmp_path / "workspace.toml"
    )
    try:
        assert isinstance(workspace, LayeredWorkspace)
    finally:
        cli_workspace.close_workspace(workspace)


def test_open_workspace_falls_back_to_the_toml_model(tmp_path: Path) -> None:
    monkeypatch_workspace = cli_workspace.open_workspace(
        db_path=tmp_path / "missing.db", config_path=tmp_path / "workspace.toml"
    )
    assert isinstance(monkeypatch_workspace, CoreConfigWorkspace)


def test_get_context_reads_the_default_user_from_the_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "workspace.db"

    async def seed() -> None:
        workspace = LayeredWorkspace.from_paths(db_path)
        try:
            await workspace.set_setting(
                ("workspace", "global"), "default_user", ["user", "1"]
            )
            await workspace.upsert_user_profile(
                ("user", "1"), inat_user_id=545640, inat_place_id=6853
            )
        finally:
            workspace.close()

    asyncio.run(seed())
    monkeypatch.setattr(
        cli_main,
        "open_workspace",
        lambda: LayeredWorkspace.from_paths(
            db_path, config_path=tmp_path / "workspace.toml"
        ),
    )

    ctx = asyncio.run(cli_main.get_context())
    try:
        assert isinstance(ctx.workspace, LayeredWorkspace)
        assert ctx.author.id == "1"
        assert ctx.author.inat_user_id == 545640
        assert ctx.author.inat_place_id == 6853
    finally:
        cli_workspace.close_workspace(ctx.workspace)


def test_do_command_unbalanced_quote_is_reported_not_raised(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A parser `BadArgument` is an `ArgumentError`: report it, do not traceback."""

    class ParseErrorCommands:
        format = Format.markdown
        console = Console(file=StringIO(), force_terminal=False)

        async def obs(self, ctx: Any, *args: Any) -> str:
            NaturalParser().parse(" ".join(args))
            return "unreachable"

    asyncio.run(
        cli_main.do_command(
            ParseErrorCommands(), "obs", SimpleNamespace(), "by", '"unterminated'
        )
    )

    err = capsys.readouterr().err
    assert "No closing quotation" in err
    assert "Traceback" not in err


def test_do_command_user_me_dispatches_and_prints_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[Any, tuple[Any, ...]]] = []
    printed: list[tuple[Any, Any, Any]] = []

    class FakeCommands:
        format = "plain"
        console = Console(file=StringIO(), force_terminal=False)

        async def user(self, ctx: Any, *args: Any) -> str:
            calls.append((ctx, args))
            return "User: benarmstrong (@benarmstrong)"

    monkeypatch.setattr(
        cli_main,
        "print_output",
        lambda resp, fmt, con: printed.append((resp, fmt, con)),
    )

    ctx = SimpleNamespace(workspace=SimpleNamespace(default_user="me"))
    commands = FakeCommands()

    asyncio.run(cli_main.do_command(commands, "user", ctx, "me"))

    assert calls == [(ctx, ("me",))]
    assert printed == [
        ("User: benarmstrong (@benarmstrong)", "plain", commands.console)
    ]


def test_do_command_user_me_lookup_error_writes_stderr(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class FailingCommands:
        format = "plain"
        console = Console(file=StringIO(), force_terminal=False)

        async def user(self, ctx: Any, *args: Any) -> str:
            raise LookupError("Unknown iNaturalist user: me")

    ctx = SimpleNamespace()
    asyncio.run(cli_main.do_command(FailingCommands(), "user", ctx, "me"))

    err = capsys.readouterr().err
    assert "Unknown iNaturalist user: me" in err


def test_unknown_top_level_option_reports_unknown_option_and_exits_2(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["dronefly", "-x"])

    with pytest.raises(SystemExit) as exc_info:
        cli_main.main()

    err = capsys.readouterr().err
    assert exc_info.value.code == 2
    assert "Unknown option: -x" in err
    assert "No such command" not in err


def test_cli_import_and_export_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    places_dir = tmp_path / "places"
    places_dir.mkdir()
    (places_dir / "canada.toml").write_text(
        """
[aliases.place]
ns = { id = 6789, slug = "nova-scotia-ca", region = "atlantic" }
""".strip() + "\n",
        encoding="utf-8",
    )

    ws_path = tmp_path / "workspace.toml"
    ws_path.write_text(
        """
[aliases]
place = "./places/canada.toml"

[workspace.global]
default_place = "ns"

[workspace.bluff]
default_place = "ns"
""".strip() + "\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "state.db"
    exported_path = tmp_path / "exported.toml"

    monkeypatch.setattr(
        sys, "argv", ["dronefly", "import", str(ws_path), "--db", str(db_path)]
    )
    cli_main.main()

    assert db_path.is_file()
    conn = sqlite3.connect(db_path)
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "scopes",
            "scoped_settings",
            "scoped_aliases",
            "user_profiles",
        } <= tables
    finally:
        conn.close()

    monkeypatch.setattr(
        sys,
        "argv",
        ["dronefly", "export", str(exported_path), "--db", str(db_path)],
    )
    cli_main.main()

    assert exported_path.is_file()
    assert "bluff" in exported_path.read_text(encoding="utf-8")


def test_cli_import_missing_file_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "nope.toml"
    monkeypatch.setattr(sys, "argv", ["dronefly", "import", str(missing)])

    with pytest.raises(SystemExit) as exc_info:
        cli_main.main()

    err = capsys.readouterr().err
    assert exc_info.value.code == 2
    assert "nope.toml" in err


def test_cli_import_red_instance_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    red_cfg = tmp_path / "config.json"
    cog_dir = tmp_path / "data" / "cogs" / "INatCog"
    cog_dir.mkdir(parents=True)

    settings_file = cog_dir / "settings.json"
    settings_file.write_text('{"1607": {"GUILD": {}, "USER": {}}}', encoding="utf-8")
    red_cfg.write_text(
        json.dumps(
            {
                "Apis": {
                    "DATA_PATH": str(tmp_path / "data"),
                    "COG_PATH_APPEND": "cogs",
                    "STORAGE_TYPE": "JSON",
                }
            }
        ),
        encoding="utf-8",
    )

    db_path = tmp_path / "from_red.db"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "dronefly",
            "import",
            "Apis",
            "--format",
            "red",
            "--red-config",
            str(red_cfg),
            "--db",
            str(db_path),
        ],
    )
    cli_main.main()
    assert db_path.is_file()


def test_resolve_and_build_from_red_settings_json(tmp_path: Path) -> None:
    red_cfg = tmp_path / "config.json"
    cog_dir = tmp_path / "data" / "cogs" / "INatCog"
    cog_dir.mkdir(parents=True)
    settings_path = cog_dir / "settings.json"

    payload = {
        "1607": {
            "GUILD": {
                "615263302485803019": {
                    "home": 6712,
                    "dot_taxon": False,
                    "places": {"ns": 6853, "blufftrailns": 130864},
                    "projects": {"twt": 126476},
                    "event_projects": {
                        "twt": {
                            "project_id": "126476",
                            "main": False,
                            "role": None,
                            "teams": None,
                            "emoji": None,
                        }
                    },
                }
            },
            "USER": {
                "443127883846647808": {
                    "inat_user_id": 545640,
                    "known_in": [525711945270296587, 615263302485803019],
                    "known_all": True,
                    "server": 615263302485803019,
                    "home": 6853,
                }
            },
            "TEXTCHANNEL": {"624603879752990720": {"autoobs": True}},
            "MEMBER": {
                "615263302485803019": {"443127883846647808": {"auto_respond": "always"}}
            },
            "GLOBAL": {"users_cache": {"545640": {"total_results": 1}}},
        }
    }
    settings_path.write_text(json.dumps(payload), encoding="utf-8")
    red_cfg.write_text(
        json.dumps(
            {
                "Apis": {
                    "DATA_PATH": str(tmp_path / "data"),
                    "COG_PATH_APPEND": "cogs",
                    "STORAGE_TYPE": "JSON",
                }
            }
        ),
        encoding="utf-8",
    )

    resolved = resolve_red_inat_settings_path("Apis", red_config_path=red_cfg)
    assert resolved == settings_path

    bundle = build_from_red_settings_json(resolved)
    scope_keys = {s.scope_key for s in bundle.scopes}
    assert ("workspace", "615263302485803019") in scope_keys
    assert ("workspace", "525711945270296587") in scope_keys

    home_settings = [
        s
        for s in bundle.settings
        if s.scope_key == ("workspace", "615263302485803019")
        and s.name == "inat_place_id"
    ]
    assert len(home_settings) == 1
    assert home_settings[0].value == 6712

    place_aliases = [
        a
        for a in bundle.aliases
        if a.scope_key == ("workspace", "615263302485803019") and a.kind == "place"
    ]
    assert {
        (a.alias, a.target_id, a.metadata.get("source_file")) for a in place_aliases
    } == {
        ("ns", 6853, str(settings_path)),
        ("blufftrailns", 130864, str(settings_path)),
    }


def test_cli_toml_import_and_export_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    places_dir = tmp_path / "places"
    places_dir.mkdir()
    (places_dir / "canada.toml").write_text(
        """
[aliases.place]
ns = 6853
blufftrailns = 130864
""".strip() + "\n",
        encoding="utf-8",
    )

    ws_path = tmp_path / "workspace.toml"
    ws_path.write_text(
        """
[aliases]
place = "./places/canada.toml"

[defaults]
inat_place_id = 6853

[workspace.1]

[workspace.1.defaults]
inat_place_id = 130864
""".strip() + "\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "workspace.db"
    exported_path = tmp_path / "exported.toml"

    monkeypatch.setattr(
        sys,
        "argv",
        ["dronefly", "import", str(ws_path), "--db", str(db_path)],
    )
    cli_main.main()
    assert db_path.is_file()

    monkeypatch.setattr(
        sys,
        "argv",
        ["dronefly", "export", str(exported_path), "--db", str(db_path)],
    )
    cli_main.main()
    assert exported_path.is_file()

    parsed = tomllib.loads(exported_path.read_text(encoding="utf-8"))
    assert "workspace" in parsed
    assert "1" in parsed["workspace"]
