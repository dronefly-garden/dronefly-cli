"""Tests for Taxon command."""

# pylint: disable=missing-class-docstring, no-self-use, missing-function-docstring
# pylint: disable=redefined-outer-name

import asyncio
import re

import pytest
import pytest_asyncio

from dronefly.core.commands.exceptions import ArgumentError
from dronefly_cli.commands import CLICommands
from dronefly.core.models.context import Context  # noqa: F401
from dronefly.core.models.workspace import CoreConfigWorkspace

from dronefly_cli.tests.conftest import MINIMAL_WORKSPACE_TOML


@pytest.fixture
def ctx():
    return Context()


@pytest_asyncio.fixture(loop_scope="session")
async def cmd():
    event_loop = asyncio.get_running_loop()
    workspace = CoreConfigWorkspace.from_toml(MINIMAL_WORKSPACE_TOML)
    return CLICommands(loop=event_loop, workspace=workspace)


# TODO: Mock communication with iNatClient
@pytest.mark.asyncio(loop_scope="session")
async def test_taxon_with_result(cmd, ctx):
    response = re.sub(r"\[[0-9,]*?\]", "[19,999,999]", await cmd.taxon(ctx, "birds"))
    assert response == (
        "[Class Aves (Birds)](https://www.inaturalist.org/taxa/3)\nis a class with "
        "[19,999,999](https://www.inaturalist.org/observations?verifiable=true&taxon_id=3) "
        "observations 🟩 "
        "[native in United States](https://www.inaturalist.org/listed_taxa/127259059) "
        "in: \n> **Animalia** > \n> **Chordata** > Vertebrata"
    )


@pytest.mark.asyncio(loop_scope="session")
async def test_taxon_with_no_result(cmd, ctx):
    with pytest.raises(LookupError) as err:
        await cmd.taxon(ctx, "xyzzy")
        assert str(err) == "Nothing found"


@pytest.mark.asyncio(loop_scope="session")
async def test_taxon_with_group_macro(cmd, ctx):
    with pytest.raises(ArgumentError) as err:
        await cmd.taxon(ctx, "herps")
        assert str(err) == "Not a taxon"


@pytest.mark.asyncio(loop_scope="session")
async def test_taxon_list_with_result(cmd, ctx):
    response = re.sub(
        r"`[0-9,]*?`(\N{BLACK RIGHT-POINTING SMALL TRIANGLE})",
        r"`999999`\1",
        await cmd.taxon_list(ctx, "homo"),
    )
    assert response == """Children of Genus *Homo* (Ancestral and Modern Humans)

`999999`\N{BLACK RIGHT-POINTING SMALL TRIANGLE}**__[Homo sapiens](https://www.inaturalist.org/observations?verifiable=true&taxon_id=43584)__**

`1` species

Total: 1 child taxa"""  # noqa: E501
