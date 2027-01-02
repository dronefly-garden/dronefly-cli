"""Tests for the CLI's user commands (add, remove, list, set, show)."""

# pylint: disable=missing-function-docstring,redefined-outer-name
import asyncio
from contextlib import contextmanager

import pytest
import pytest_asyncio
from pyinaturalist.models import Place, User

from dronefly_cli.commands import CLICommands
from dronefly.core.commands.constants import Format
from dronefly.core.commands.exceptions import ArgumentError, CommandError
from dronefly.core.formatters.generic import DEFAULT_MASTER_PROJECT_EMOJI
from dronefly.core.models import Context, Workspace
from dronefly.core.models.user import User as DroneflyUser
from dronefly.core.models.workspace import LayeredWorkspace


@pytest.fixture
def inat_user():
    return User(id=545640, login="tester", name="Test User")


@pytest.fixture
def workspace():
    return Workspace(
        event_projects={"ever": {"project_id": 0, "main": True}},
        users={"1": {"inat_user_id": 545640, "is_member": True}},
        default_user=1,
    )


@pytest.fixture
def ctx(workspace):
    return Context(author=DroneflyUser(id=1, inat_user_id=545640), workspace=workspace)


@pytest_asyncio.fixture(loop_scope="session")
async def cmd(workspace, inat_user):
    loop = asyncio.get_running_loop()
    commands = CLICommands(loop=loop, format=Format.markdown, workspace=workspace)
    commands.inat_client = FakeINatClient(
        FakeClient(inat_user, search_count=12, species_count=7)
    )
    return commands


@pytest.mark.asyncio(loop_scope="session")
async def test_user_me_includes_member_badge(cmd, ctx):
    response = await cmd.user(ctx, "me")
    assert response.splitlines()[0].endswith(DEFAULT_MASTER_PROJECT_EMOJI)
    assert "tester" in response


@pytest.mark.asyncio(loop_scope="session")
async def test_user_empty_input_behaves_like_me(cmd, ctx):
    response = await cmd.user(ctx, "")
    assert response.splitlines()[0].endswith(DEFAULT_MASTER_PROJECT_EMOJI)


@pytest.mark.asyncio(loop_scope="session")
async def test_user_local_ref_includes_member_badge(cmd, ctx):
    response = await cmd.user(ctx, "#1")
    assert response.splitlines()[0].endswith(DEFAULT_MASTER_PROJECT_EMOJI)


@pytest.mark.asyncio(loop_scope="session")
async def test_user_inat_login_has_no_member_badge(cmd, ctx):
    response = await cmd.user(ctx, "tester")
    assert DEFAULT_MASTER_PROJECT_EMOJI not in response
    assert "tester" in response


# --- Writable workspace: `user add`, `user remove`, `user list` ---


class FakeUserTable:
    """Fake `client.users` resolving iNat ids and logins from a fixed table."""

    def __init__(self, users):
        self._users = {}
        for user in users:
            self._users[str(user.id)] = user
            self._users[user.login] = user

    def from_ids(self, user_ids):
        refs = [user_ids] if isinstance(user_ids, (str, int)) else list(user_ids)

        async def gen():
            for ref in refs:
                user = self._users.get(str(ref))
                if user is not None:
                    yield user

        return gen()


class FakePlaceTable:
    """Fake `client.places` resolving ids and autocomplete from a fixed table."""

    def __init__(self, places):
        self._places = list(places)

    def from_ids(self, place_id):
        async def gen():
            for place in self._places:
                if str(place.id) == str(place_id):
                    yield place

        return gen()

    def autocomplete(self, q=None, limit=1):
        matches = [
            place
            for place in self._places
            if q and q.lower() in place.display_name.lower()
        ]

        async def gen():
            for place in matches[:limit]:
                yield place

        return gen()


class FakeUserClient:
    """Fake iNat client knowing only the user and place endpoints."""

    def __init__(self, users, places=()):
        self.ctx = None
        self.users = FakeUserTable(users)
        self.places = FakePlaceTable(places)


TESTER = User(id=545640, login="tester", name="Test User")
KUEDA = User(id=1, login="kueda", name="Ken-ichi Ueda")
NOVA_SCOTIA = Place(id=6853, name="Nova Scotia", display_name="Nova Scotia, CA")


@pytest_asyncio.fixture(loop_scope="session")
async def layered_workspace():
    workspace = LayeredWorkspace.from_paths(":memory:")
    # What `dronefly init` writes: the default user is local user #1.
    await workspace.set_setting(("workspace", "global"), "default_user", ["user", "1"])
    yield workspace
    workspace.close()


@pytest.fixture
def layered_ctx(layered_workspace):
    return Context(author=DroneflyUser(id=1), workspace=layered_workspace)


@pytest_asyncio.fixture(loop_scope="session")
async def layered_cmd(layered_workspace):
    loop = asyncio.get_running_loop()
    commands = CLICommands(
        loop=loop, format=Format.markdown, workspace=layered_workspace
    )
    commands.inat_client = FakeINatClient(
        FakeUserClient([TESTER, KUEDA], places=[NOVA_SCOTIA])
    )
    return commands


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_stores_the_inat_link(layered_cmd, layered_ctx):
    response = await layered_cmd.user_add(layered_ctx, "tester")

    assert "Added user #1" in response
    assert "Test User (tester)" in response
    assert "iNat user id 545640" in response
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.inat_user_id == 545640


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_accepts_an_inat_user_id(layered_cmd, layered_ctx):
    response = await layered_cmd.user_add(layered_ctx, "1")

    assert "iNat user id 1)" in response
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.inat_user_id == 1


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_replaces_and_reports_the_previous_user(
    layered_cmd, layered_ctx
):
    await layered_cmd.user_add(layered_ctx, "tester")
    response = await layered_cmd.user_add(layered_ctx, "kueda")

    assert response.splitlines()[0] == (
        "Replaced: [Test User (tester)](https://www.inaturalist.org/people/tester)"
    )
    assert "Added user #1" in response
    assert "iNat user id 1)" in response
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.inat_user_id == 1


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_same_user_again_is_an_argument_error(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    with pytest.raises(ArgumentError, match="User already added."):
        await layered_cmd.user_add(layered_ctx, "545640")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_unknown_user_is_not_found(layered_cmd, layered_ctx):
    with pytest.raises(LookupError, match="User not found."):
        await layered_cmd.user_add(layered_ctx, "nobodyhere")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_needs_an_inat_user(layered_cmd, layered_ctx):
    with pytest.raises(ArgumentError, match="login or iNat user id"):
        await layered_cmd.user_add(layered_ctx, "  ")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_without_a_database_says_to_init(cmd, ctx):
    """The read-only TOML workspace cannot store profiles; say how to get one."""
    with pytest.raises(CommandError, match="dronefly init --with-db"):
        await cmd.user_add(ctx, "tester")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_remove_deletes_the_profile(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    response = await layered_cmd.user_remove(layered_ctx)

    assert "Removed user #1: iNat user id 545640" in response
    assert await layered_cmd.workspace.get_user_profile(("user", "1")) is None


@pytest.mark.asyncio(loop_scope="session")
async def test_user_remove_without_a_profile_is_reported(layered_cmd, layered_ctx):
    response = await layered_cmd.user_remove(layered_ctx)

    assert response == "No stored user #1."


@pytest.mark.asyncio(loop_scope="session")
async def test_user_remove_a_named_local_user(layered_cmd, layered_ctx):
    await layered_cmd.workspace.upsert_user_profile(("user", "1"), inat_user_id=545640)
    await layered_cmd.workspace.upsert_user_profile(("user", "2"), inat_user_id=1)

    response = await layered_cmd.user_remove(layered_ctx, "#2")

    assert "Removed user #2: iNat user id 1" in response
    assert await layered_cmd.workspace.get_user_profile(("user", "2")) is None
    assert await layered_cmd.workspace.get_user_profile(("user", "1")) is not None


@pytest.mark.asyncio(loop_scope="session")
async def test_user_remove_without_a_database_says_to_init(cmd, ctx):
    with pytest.raises(CommandError, match="dronefly init --with-db"):
        await cmd.user_remove(ctx)


@pytest.mark.asyncio(loop_scope="session")
async def test_user_list_shows_stored_profiles(layered_cmd, layered_ctx):
    await layered_cmd.workspace.upsert_user_profile(
        ("user", "1"), inat_user_id=545640, inat_place_id=6853, lang="en"
    )
    await layered_cmd.workspace.upsert_user_profile(
        ("user", "2"), inat_user_id=1, known_all=True
    )

    response = await layered_cmd.user_list(layered_ctx)

    lines = response.splitlines()
    assert lines[0].startswith("#1: ")
    assert "Test User (tester)" in lines[0]
    assert "place 6853" in lines[0]
    assert "lang en" in lines[0]
    assert lines[1].startswith("#2: ")
    assert "Ken-ichi Ueda (kueda)" in lines[1]
    assert "known all" in lines[1]


@pytest.mark.asyncio(loop_scope="session")
async def test_user_list_empty_workspace(layered_cmd, layered_ctx):
    assert await layered_cmd.user_list(layered_ctx) == "No stored users."


@pytest.mark.asyncio(loop_scope="session")
async def test_user_list_without_a_database_says_to_init(cmd, ctx):
    with pytest.raises(CommandError, match="dronefly init --with-db"):
        await cmd.user_list(ctx)


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_shows_settings(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")
    await layered_cmd.user_set(layered_ctx, "home", "6853")
    await layered_cmd.user_set(layered_ctx, "lang", "en")

    response = await layered_cmd.user_set(layered_ctx)

    assert response.splitlines() == [
        "home: [Nova Scotia, CA](https://www.inaturalist.org/places/6853)",
        "lang: en",
    ]


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_shows_one_setting(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    assert await layered_cmd.user_set(layered_ctx, "home") == "home: none"
    assert await layered_cmd.user_set(layered_ctx, "lang") == "lang: none"


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_home_resolves_a_place_name(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    response = await layered_cmd.user_set(layered_ctx, "home", "Nova", "Scotia")

    assert "Nova Scotia, CA" in response
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.inat_place_id == 6853
    # The session's own defaults follow the stored profile.
    assert layered_ctx.author.inat_place_id == 6853


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_home_accepts_an_id(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    response = await layered_cmd.user_set(layered_ctx, "home", "6853")

    assert "Nova Scotia, CA" in response


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_home_unknown_place(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    with pytest.raises(LookupError, match="Place not found."):
        await layered_cmd.user_set(layered_ctx, "home", "nowhere-at-all")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_lang_is_normalized(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    response = await layered_cmd.user_set(layered_ctx, "lang", "zh-CN")

    assert response == "lang: zh-cn"
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.lang == "zh-cn"
    assert layered_ctx.author.inat_lang == "zh-cn"


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_lang_rejects_junk(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    with pytest.raises(ArgumentError, match="only letters or a dash"):
        await layered_cmd.user_set(layered_ctx, "lang", "english!")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_clears_home_and_lang(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")
    await layered_cmd.user_set(layered_ctx, "home", "6853")
    await layered_cmd.user_set(layered_ctx, "lang", "en")

    assert await layered_cmd.user_set(layered_ctx, "home", "clear") == "home: none"
    assert await layered_cmd.user_set(layered_ctx, "lang", "none") == "lang: none"
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.inat_place_id is None
    assert profile.lang is None
    assert layered_ctx.author.inat_place_id is None
    assert layered_ctx.author.inat_lang is None


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_refuses_discord_settings(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    for setting in ("known", "server"):
        with pytest.raises(ArgumentError, match="is a Discord setting"):
            await layered_cmd.user_set(layered_ctx, setting, "true")

    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.known_all is False


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_unknown_setting(layered_cmd, layered_ctx):
    await layered_cmd.user_add(layered_ctx, "tester")

    with pytest.raises(ArgumentError, match="Unknown setting: bogus"):
        await layered_cmd.user_set(layered_ctx, "bogus", "1")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_needs_a_stored_user(layered_cmd, layered_ctx):
    with pytest.raises(LookupError, match="No stored user #1"):
        await layered_cmd.user_set(layered_ctx, "lang", "en")


@pytest.mark.asyncio(loop_scope="session")
async def test_user_set_without_a_database_says_to_init(cmd, ctx):
    with pytest.raises(CommandError, match="dronefly init --with-db"):
        await cmd.user_set(ctx)


@pytest.mark.asyncio(loop_scope="session")
async def test_user_add_accepts_a_profile_url(layered_cmd, layered_ctx):
    response = await layered_cmd.user_add(
        layered_ctx, "https://www.inaturalist.org/people/kueda"
    )

    assert "iNat user id 1)" in response
    profile = await layered_cmd.workspace.get_user_profile(("user", "1"))
    assert profile is not None
    assert profile.inat_user_id == 1


class FakePaginator:
    """Minimal async paginator exposing only async_count()."""

    def __init__(self, count):
        self._count = count

    async def async_count(self):
        return self._count


class FakeObservations:
    """Fake observations endpoint returning canned counts."""

    def __init__(self, search_count=0, species_count=0):
        self.search_total = search_count
        self.species_total = species_count
        self.search_calls = []
        self.species_calls = []

    def search(self, **kwargs):
        self.search_calls.append(kwargs)
        return FakePaginator(self.search_total)

    async def species_count(self, **kwargs):
        self.species_calls.append(kwargs)
        return self.species_total


class FakeUsers:
    """Fake users endpoint yielding a single canned user."""

    def __init__(self, user):
        self._user = user

    def from_ids(self, _user_id):
        async def gen():
            yield self._user

        return gen()


class FakeClient:
    """Fake iNat client with just the endpoints used by user queries."""

    def __init__(self, user=None, search_count=0, species_count=0):
        self.ctx = None
        self.users = FakeUsers(user)
        self.observations = FakeObservations(search_count, species_count)


class FakeINatClient:
    """Stand-in for iNatClient supporting set_ctx() as a context manager."""

    def __init__(self, client):
        self._client = client

    @contextmanager
    def set_ctx(self, ctx):
        self._client.ctx = ctx
        yield self._client
