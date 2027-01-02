#!/usr/bin/env python
import asyncio
import io
import os
import re
import sys
import readline
from inspect import getmembers, isroutine
from typing import Any

from dronefly.core import Commands, Format
from dronefly.core.models import Context, User as DroneflyUser
from dronefly.core.models.workspace import CoreConfigWorkspace
from dronefly.core.commands import ArgumentError, CommandError
from dronefly.core.constants import INAT_USER_DEFAULT_PARAMS
from rich.console import Console
from rich.markdown import Markdown

from .commands import CLICommands
from .init_cmd import run_init
from .workspace import close_workspace, open_workspace, resolve_default_user_key
from .workspace_cmd import run_import, run_export

console = Console()
err_console = Console(stderr=True)
histfile = os.path.expanduser("~/.dronefly_history")
histfile_size = 1000


def parse_cli_options(argv: list[str]) -> tuple[Format, bool, list[str]]:
    """Extract leading CLI flags and resolve Rich vs. Markdown mode."""
    forced_format: Format | None = None
    show_help = False
    remaining: list[str] = []

    parsing_flags = True
    for arg in argv:
        if parsing_flags and arg == "--":
            parsing_flags = False
            continue
        if parsing_flags and arg in ("-h", "--help"):
            show_help = True
            continue
        if parsing_flags and arg in ("--rich", "--markdown"):
            selected = Format.rich if arg == "--rich" else Format.markdown
            if forced_format is not None and forced_format != selected:
                raise ArgumentError("Cannot specify both --rich and --markdown.")
            forced_format = selected
            continue
        if parsing_flags and arg.startswith("-") and arg != "-":
            raise ArgumentError(f"Unknown option: {arg}")
        parsing_flags = False
        remaining.append(arg)

    if forced_format is not None:
        return forced_format, show_help, remaining

    output_format = Format.rich if sys.stdout.isatty() else Format.markdown
    return output_format, show_help, remaining


def print_output(response, output_format: Format, active_console: Console) -> None:
    """Emit command output using Rich on TTYs or raw stdout in Markdown mode."""
    if response is None:
        return
    if output_format == Format.markdown:
        if isinstance(response, list):
            print(*response)
        else:
            print(response)
    else:
        if isinstance(response, list):
            active_console.print(*response)
        else:
            active_console.print(response)


def get_styled_prompt_str(markup: str = "[bold gold1](=)[/bold gold1] ") -> str:
    """Renders Rich markup into a raw ANSI prompt string safely."""
    buffer = io.StringIO()
    temp_console = Console(file=buffer, force_terminal=True)
    temp_console.print(markup, end="")
    raw_prompt = buffer.getvalue()

    # Apply GNU readline non-printing wrappers (\001 and \002) if needed
    # - See: Textualize/rich#2293
    return re.sub(r"(\x1b\[[0-9;]*m)", r"\001\1\002", raw_prompt)


def is_port_service(func) -> bool:
    """True for a core `Commands` service, which is API for ports, not a CLI command."""
    function = getattr(func, "__func__", func)
    return getattr(Commands, getattr(function, "__name__", ""), None) is function


def cli_command_members() -> list[tuple[str, Any]]:
    """Public routines that CLICommands defines as CLI commands.

    Public routines inherited from the port-neutral `Commands` base are services that
    ports call (`run_user`, `run_user_add`, `run_user_set`, `run_user_remove`); they
    are not user-facing commands, so they are left out of the help index and are not
    dispatchable. A CLI command that shadows such a name is its own routine and counts.
    """
    return [
        member
        for member in getmembers(CLICommands, predicate=isroutine)
        if member[0][0] != "_" and not is_port_service(member[1])
    ]


async def help(ctx, *args):
    """Show help
    Usage:
                 help             Show help index
                 help <command>   Show help for command"""  # noqa: E501

    if len(args) == 0:
        return format_commands_index()
    command_name = "_".join(args)
    if command_name[0] != "_":
        if command_name == "help":
            command = help
        else:
            command = getattr(CLICommands, command_name, None)
        if callable(command) and not is_port_service(command):
            return f"Command:     {command_name.replace('_', ' ')}\nDescription: {command.__doc__}"
    return f"No help for: {' '.join(args)}"


async def do_command(commands, command_str: str, ctx: Context, *args):
    try:
        command = None
        _args = [*args]
        if len(_args) > 0:
            subcommand = "_".join([command_str, _args[0]])
            command = getattr(commands, subcommand, None)
            if command:
                _args.pop(0)
        if command_str == "help":
            command = help
        if not command:
            command = getattr(commands, command_str, None)
        if not callable(command) or is_port_service(command):
            raise CommandError(f"No such command: {command_str}")
        # TODO: Use command signatures to provide argument validation and conversion.
        if (
            command_str not in ["life", "next", "prev", "page", "help", "init", "user"]
        ) and not _args:
            raise ArgumentError("No arguments")
        if command_str in ["next", "prev"] and _args:
            raise ArgumentError("No argument expected")
        if command_str in ["page"] and len(_args) > 1:
            raise ArgumentError("Too many arguments")
        # Argument conversion, if necessary:
        if command_str in ["page", "sel"] and len(_args):
            response = await command(ctx, int(_args[0]))
        else:
            response = await command(ctx, *_args)
        print_output(response, commands.format, commands.console)
    except (ArgumentError, CommandError, LookupError) as err:
        if commands.format == Format.rich:
            err_console.print(Markdown(str(err)))
        else:
            print(err, file=sys.stderr)


def format_commands_index() -> str:
    """Format public CLICommands routines plus the standalone help command."""
    command_entries = [*cli_command_members(), ("help", help)]
    command_entries.sort(key=lambda item: item[0])
    width = max(len(name) for name, _ in command_entries)

    lines: list[str] = []
    for name, fn in command_entries:
        line = name.replace("_", " ").ljust(width)
        if fn.__doc__:
            line += "    " + fn.__doc__.splitlines()[0]
        lines.append(line)
    return "\n".join(lines)


def format_cli_help(cli_commands_help: str | None = None) -> str:
    """Render top-level CLI options/commands separate from Dronefly commands."""
    cli_section = "\n".join(
        [
            "CLI Options:",
            "  -h, --help          Show this help message and exit",
            "  --rich              Force Rich terminal formatting",
            "  --markdown          Force Markdown output formatting",
            "",
            "CLI Commands:",
            "  init                Initialize config and Schema v5 SQLite database",
            "  import <source>     Import workspace state into SQLite",
            "    <source>          TOML file path (default) or Red-DiscordBot instance name",
            "    --format FMT      Source format: toml (default) or red",
            "    --red-config PATH Path to Red config.json (with --format red)",
            "    --db PATH         Target SQLite database path",
            "    --force           Overwrite existing database",
            "  export <out.toml>   Export workspace state from SQLite to TOML",
            "    --db PATH         Source SQLite database path",
            "    --force           Overwrite existing TOML file",
        ]
    )
    commands_section = "\n".join(
        [
            "Dronefly Commands:",
            format_commands_index(),
        ]
    )
    if cli_commands_help:
        cli_section = f"{cli_section}\n\n{cli_commands_help}"
    return f"{cli_section}\n\n{commands_section}"


async def get_context():
    workspace = open_workspace()
    default_user_id = await resolve_default_user_key(workspace)
    # Persist the resolved default on the TOML model so downstream workspace
    # lookups (e.g. the `user me` membership/badge check) see the same user key
    # that was used to build this context, even when the config does not set
    # `default_user`. The layered workspace reads its `default_user` setting
    # through `default_user_ref()` instead.
    if isinstance(workspace, CoreConfigWorkspace):
        workspace.default_user = default_user_id
    user_config = await workspace.user(default_user_id)
    user_params = {"id": default_user_id}
    for param in ("inat_user_id", *INAT_USER_DEFAULT_PARAMS):
        param_value = None
        if user_config:
            param_value = user_config.get(param)
            if param_value is None and param == "inat_lang":
                # A stored user profile names the preferred language `lang`.
                param_value = user_config.get("lang")
        if not param_value:
            param_value = os.environ.get(param.upper())
            if param_value and param_value.isnumeric():
                param_value = int(param_value)
        if param_value:
            user_params[param] = param_value
    user = DroneflyUser(**user_params)
    ctx = Context(author=user, workspace=workspace)
    return ctx


def read_history(histfile):
    if os.path.exists(histfile):
        readline.read_history_file(histfile)


def write_history(histfile, histfile_size):
    readline.set_history_length(histfile_size)
    readline.write_history_file(histfile)


async def start_command_loop(commands, ctx, histfile, histfile_size):
    try:
        read_history(histfile)

        prompt = "[bold gold1](=)[/bold gold1] "
        use_readline_wrappers = getattr(readline, "backend", "readline") == "readline"
        prompt_str = get_styled_prompt_str(prompt) if use_readline_wrappers else None

        while True:
            try:
                if prompt_str:
                    _line = input(prompt_str).rstrip()
                else:
                    console.print(prompt, end="")
                    _line = input().rstrip()
            except EOFError:
                raise EOFError
            if not _line:
                if not ctx.page_formatter:
                    continue
                _line = "next"
            if _line.lower() in ("q", "quit"):
                write_history(histfile, histfile_size)
                break
            args = _line.split(" ")
            command = args[0]
            args.remove(command)
            await do_command(commands, command, ctx, *args)
    except (KeyboardInterrupt, EOFError):
        write_history(histfile, histfile_size)
        console.print()


async def start():
    try:
        output_format, show_help, cli_args = parse_cli_options(sys.argv[1:])
        active_console = (
            Console(force_terminal=True) if output_format == Format.rich else console
        )
        if show_help:
            print_output(format_cli_help(), output_format, active_console)
            return
        if len(cli_args) > 0 and cli_args[0] == "init":
            try:
                summary = await run_init(tuple(cli_args[1:]))
            except (ValueError, FileExistsError) as err:
                raise ArgumentError(str(err)) from err
            print_output(summary, output_format, active_console)
            return
        if len(cli_args) > 0 and cli_args[0] == "import":
            try:
                summary = await run_import(tuple(cli_args[1:]))
            except (ValueError, FileNotFoundError, FileExistsError) as err:
                raise ArgumentError(str(err)) from err
            print_output(summary, output_format, active_console)
            return
        if len(cli_args) > 0 and cli_args[0] == "export":
            try:
                summary = await run_export(tuple(cli_args[1:]))
            except (ValueError, FileNotFoundError, FileExistsError) as err:
                raise ArgumentError(str(err)) from err
            print_output(summary, output_format, active_console)
            return
    except ArgumentError as err:
        print(err, file=sys.stderr)
        sys.exit(2)

    ctx = await get_context()

    loop = asyncio.get_running_loop()
    commands = CLICommands(
        loop=loop,
        format=output_format,
        console=active_console,
        workspace=ctx.workspace,
    )
    try:
        if len(cli_args) == 0:
            ctx.per_page = 20
            await start_command_loop(commands, ctx, histfile, histfile_size)
        else:
            ctx.per_page = 0
            command = cli_args[0]
            args = cli_args[1:]
            await do_command(commands, command, ctx, *args)
    finally:
        close_workspace(ctx.workspace)


def main():
    asyncio.run(start())


if __name__ == "__main__":
    main()
