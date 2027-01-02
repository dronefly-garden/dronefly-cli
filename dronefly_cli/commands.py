"""The CLI's command layer.

Commands are the words a CLI user types (`taxon`, `user add`, ...). Each is a
thin wrapper over a port-neutral service in `dronefly.core.commands` plus the
CLI's own wording; the workspace is the session's (`ctx.workspace`). See
`dronefly-core/docs/commands.md` for the layers.
"""

import re

from requests import HTTPError

from rich.console import Console

from dronefly.core.constants import (
    RANK_EQUIVALENTS,
    RANKS_FOR_LEVEL,
    RANK_KEYWORDS,
    RANK_LEVELS,
    WORKSPACE_DB_PATH,
)
from dronefly.core.parsers.constants import VALID_OBS_SORT_BY
from dronefly.core.query import (
    get_place_count,
    get_user_count,
    get_user_count_total,
    match_place,
    match_user,
    normalize_user_ref,
    parse_user_reference,
    prepare_query,
    prepare_query_for_search_obs,
    QueryResponse,
    QueryValueError,
)
from dronefly.core.query.formatters import get_query_taxon_formatter
from dronefly.core.formatters.generic import (
    format_obs_spp_count,
    format_user_link,
    format_user_settings,
    ObservationDisplay,
    ObservationSearchDisplay,
    TaxonListDisplay,
    CountsDisplay,
    UserDisplay,
    p,
)
from dronefly.core.menus.counts import CountsSource
from dronefly.core.menus.taxon_list import TaxonListSource
from dronefly.core.menus.observation_search import ObservationSearchSource
from dronefly.core.models import Context, ScopeKey, UserCount

from dronefly.core.commands import (
    ArgumentError,
    CommandError,
    Commands,
    Format,
)


def _check_obs_query_fields(query_response):
    sort_by = query_response.sort_by
    if sort_by is not None and sort_by not in VALID_OBS_SORT_BY:
        raise ArgumentError(
            f"Invalid `sort by`. Must be one of: `{', '.join(VALID_OBS_SORT_BY.keys())}`"
        )


def _profile_user_key(profile) -> str:
    """Return the local user key of a stored profile (`user_key` or its scope key)."""
    if profile.user_key:
        return str(profile.user_key)
    scope_key = profile.user_scope_key or ("user", "?")
    return str(scope_key[1])


#: User settings the CLI exposes: iNat preferences, not Discord ones.
CLI_USER_SETTINGS = ("home", "lang")
#: Discord-only user settings, kept out of the CLI (edit the DB by hand if you must).
DISCORD_USER_SETTINGS = ("known", "server")
CLEAR_VALUES = ("clear", "none", "")


def _validated_lang(value: str) -> str:
    """Normalize and validate a preferred-language value (`en`, `zh-cn`, ...)."""
    lang = value.strip().lower()
    if not re.fullmatch(r"[a-z-]+", lang):
        raise ArgumentError(
            "Language must contain only letters or a dash, "
            "e.g. `en`, `de`, `zh`, `zh-CN`."
        )
    return lang


class CLICommands(Commands):
    def __init__(self, console: Console = Console(), **kwargs):
        super().__init__(**kwargs)
        self.console = console

    async def life(self, ctx: Context, *args):
        """List lifelist of taxa"""
        _args = " ".join(args) or "by me"
        query = self._parse(_args)
        per_rank = query.per or "main"
        if per_rank not in [*RANK_KEYWORDS, "leaf", "child", "main", "any"]:
            raise ArgumentError("Specify `per <rank-or-keyword>`")
        sort_by = query.sort_by or None
        if sort_by not in [None, "obs", "name"]:
            raise ArgumentError("Specify `sort by obs` or `sort by name` (default)")
        order = query.order or None
        if order not in [None, "asc", "desc"]:
            raise ArgumentError("Specify `order asc` or `order desc`")

        with self.inat_client.set_ctx(ctx) as client:
            try:
                query_response = await prepare_query(client, query)
            except QueryValueError as err:
                raise (ArgumentError(err))
            obs_args = query_response.obs_args()
            life_list = await client.observations.life_list(**obs_args)

        if not life_list:
            raise LookupError(f"No life list {query_response.obs_query_description()}")

        per_page = ctx.per_page
        with_index = self.format in (Format.markdown, Format.rich)
        taxon_list = life_list.data
        formatter = TaxonListDisplay(
            with_indent=True,
            with_index=with_index,
        )
        source = TaxonListSource(
            entries=taxon_list,
            query_response=query_response,
            formatter=formatter,
            per_page=per_page,
            per_rank=per_rank,
            sort_by=sort_by,
            order=order,
        )
        formatter.source = source
        ctx.page_formatter = formatter
        ctx.page_number = 0
        ctx.selected = 0
        title = formatter.format_title() if source.meta.taxon_count > 0 else None
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected, header=title
        )
        return self._format_markdown(formatted_page)

    async def taxon_list(self, ctx: Context, *args):
        """List child taxa"""
        query = self._parse(" ".join(args))
        per_rank = query.per or "child"
        if per_rank not in [*RANK_KEYWORDS, "child"]:
            raise ArgumentError("Specify `per <rank>` or `per child` (default)")
        _per_rank = per_rank
        rank_level = None
        sort_by = query.sort_by or None
        if sort_by not in [None, "obs", "name"]:
            raise ArgumentError("Specify `sort by obs` or `sort by name` (default)")
        order = query.order or None
        if order not in [None, "asc", "desc"]:
            raise ArgumentError("Specify `order asc` or `order desc`")

        taxon = None
        taxon_list = []
        short_description = ""
        msg = None
        with self.inat_client.set_ctx(ctx) as client:
            try:
                query_response = await prepare_query(client, query)
            except QueryValueError as err:
                raise (ArgumentError(err))
            taxon = query_response.taxon
            if not taxon:
                raise LookupError(f"No taxon {query_response.obs_query_description()}")

            taxon = await client.taxa.populate(taxon)
            _taxon_list = [
                taxon,
                *[_taxon for _taxon in taxon.children if _taxon.is_active],
            ]
            if per_rank == "child":
                short_description = "Children"
                taxon_list = _taxon_list
            else:
                _per_rank = RANK_EQUIVALENTS.get(per_rank) or per_rank
                rank_level = RANK_LEVELS[_per_rank]
                if rank_level >= taxon.rank_level:
                    raise ArgumentError(
                        "\N{WARNING SIGN}  "
                        f"**The rank `{per_rank}` is not lower than "
                        f"the taxon rank: `{taxon.rank}`.**"
                    )
                short_description = p.plural(_per_rank).capitalize()
                _children = [
                    child for child in _taxon_list if child.rank_level == rank_level
                ]
                _without_rank_ids = [
                    child.id for child in _taxon_list if child not in _children
                ]
                if len(_without_rank_ids) > 0:
                    # One chance at retrieving the remaining children, i.e. if the
                    # remainder (direct children - those at the specified rank level)
                    # don't constitute a single page of results, then show children
                    # instead.
                    descendants_paginator = client.taxa.search(
                        taxon_id=_without_rank_ids,
                        rank_level=rank_level,
                        is_active=True,
                        per_page=500,
                    )
                    descendants_aiter = aiter(descendants_paginator)
                    # The choice of 2500 as our limit is arbitrary:
                    # - will take 5 more API calls to satisfy
                    # - encompasses the largest genera (e.g. Astragalus)
                    # - meant to limit unreasonable sized queries so they don't make
                    #   excessive API demands
                    # - TODO: switch to using a local DB built from full taxonomy dump
                    #   so we can lift this restriction
                    first_descendant = await anext(descendants_aiter, None)
                    if descendants_paginator.count() > 2500:
                        short_description = "Children"
                        msg = (
                            f"\N{WARNING SIGN}  **Too many {p.plural(_per_rank)}. "
                            "Listing children instead:**"
                        )
                        _per_rank = "child"
                        taxon_list = _taxon_list
                    else:
                        # Now we can get the remaining descendants:
                        taxon_list = [*_children, first_descendant]
                        async for taxon in descendants_aiter:
                            taxon_list.append(taxon)
                else:
                    taxon_list = _children
                # List all ranks at the same level, not just the specified rank
                if _per_rank != "child":
                    _per_rank = RANKS_FOR_LEVEL[rank_level]

        per_page = ctx.per_page
        with_index = self.format in (Format.markdown, Format.rich)
        formatter = TaxonListDisplay(
            with_indent=True,
            with_index=with_index,
            short_description=short_description,
        )
        source = TaxonListSource(
            entries=taxon_list,
            query_response=query_response,
            formatter=formatter,
            per_page=per_page,
            per_rank=_per_rank,
            sort_by=sort_by,
            order=order,
        )
        formatter.source = source
        title = formatter.format_title() if source.meta.taxon_count > 0 else None
        ctx.page_formatter = formatter
        ctx.page_number = 0
        ctx.selected = 0
        title_lines = [msg] if msg else []
        if title:
            title_lines.append(title)
        title = "\n".join(title_lines)
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected, header=title
        )
        return self._format_markdown(formatted_page)

    async def next(self, ctx: Context):
        """Go to next page"""
        if not ctx.page_formatter:
            raise CommandError("Type a command that has pages first")
        ctx.page_number += 1
        if ctx.page_number > ctx.page_formatter.last_page():
            ctx.page_number = 0
        ctx.selected = 0
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected
        )
        return self._format_markdown(formatted_page)

    async def page(self, ctx: Context, page_number: int = 1):
        """Go to specified page"""
        if not ctx.page_formatter:
            raise CommandError("Type a command that has pages first")
        last_page = ctx.page_formatter.last_page() + 1
        if page_number > last_page or page_number < 1:
            msg = "Specify page 1"
            if last_page > 1:
                msg += f" through {last_page}"
            raise ArgumentError(msg)
        ctx.page_number = page_number - 1
        ctx.selected = 0
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected
        )
        return self._format_markdown(formatted_page)

    async def sel(self, ctx: Context, sel: int = 1):
        """Select entry on current page"""
        if not ctx.page_formatter:
            raise CommandError("Type a command that has pages first")
        _page = await ctx.page_formatter.source.get_page(ctx.page_number)
        page_len = len(_page)
        if sel > page_len or sel < 1:
            msg = "Specify entry 1"
            if page_len > 1:
                msg += f" through {page_len}"
            raise ArgumentError(msg)
        ctx.selected = sel - 1
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected
        )
        return self._format_markdown(formatted_page)

    async def prev(self, ctx: Context):
        """Go to previous page"""
        if not ctx.page_formatter:
            raise CommandError("Type a command that has pages first")
        ctx.page_number -= 1
        if ctx.page_number < 0:
            ctx.page_number = ctx.page_formatter.last_page()
        ctx.selected = 0
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected
        )
        return self._format_markdown(formatted_page)

    async def _get_taxon_query(self, client, *args):
        """Prepare a query with taxon required."""
        query_response = None
        query = self._parse(" ".join(args))
        if not query.main or not query.main.terms:
            raise ArgumentError("Not a taxon")
        try:
            query_response = await prepare_query(client, query)
        except QueryValueError as err:
            raise (ArgumentError(err))
        if not query_response.taxon:
            raise LookupError("Nothing found")
        query_response.taxon = await client.taxa.populate(query_response.taxon)
        return query_response

    async def _get_selected_taxon(self, client):
        """Get the currently selected taxon."""
        ctx = client.ctx
        formatter = ctx.page_formatter
        if formatter and getattr(formatter, "source", None):
            page = await formatter.source.get_page(ctx.page_number)
            taxon = await client.taxa.populate(page[ctx.selected])
        else:
            raise CommandError("Select a taxon first")
        return taxon

    def _get_counts_formatter(self, client, query_response, count):
        counts_formatter = CountsDisplay()
        ctx = client.ctx
        counts_source = CountsSource(
            entries=[count],
            query_response=query_response,
            counts_formatter=counts_formatter,
            per_page=ctx.per_page,
        )
        counts_formatter.source = counts_source
        return counts_formatter

    async def _get_query_response_from_args(self, client, *args):
        taxon = None
        if len(args) == 0 or args[0] == "sel":
            taxon = await self._get_selected_taxon(client)
            query_response = QueryResponse(taxon=taxon)
        else:
            query_response = await self._get_taxon_query(client, *args)
        return query_response

    async def taxon(self, ctx: Context, *args):
        """Show taxon"""
        with self.inat_client.set_ctx(ctx) as client:
            query_response = await self._get_query_response_from_args(client, *args)
            taxon_formatter = await get_query_taxon_formatter(
                client,
                query_response,
                lang=ctx.get_inat_user_default("inat_lang"),
                with_url=True,
            )
        response = await self._get_formatted_page(taxon_formatter)
        return self._format_markdown(response)

    async def add(self, ctx: Context, *args):
        """Add user or place to page"""
        if not (ctx.counts_formatter and ctx.counts_formatter.writable):
            return "Type a command that has writable pages first"
        user_or_place_str = " ".join(args)
        with self.inat_client.set_ctx(ctx) as client:
            add_user = isinstance(ctx.counts_formatter.source.entries[0], UserCount)
            if add_user:
                user_or_place = await match_user(client, user_or_place_str)
            else:
                user_or_place = await match_place(client, user_or_place_str)
            # TODO: update_source with added user or place and (if user) new
            # total and output updated page (advancing to next page if needed)
            formatter = ctx.counts_formatter
            source = formatter.source
            query_response = source.query_response
            if add_user:
                count = await get_user_count(client, query_response, user_or_place)
            else:
                count = await get_place_count(client, query_response, user_or_place)
            source.entries.append(count)
            formatted_counts_page = await self._get_formatted_page(formatter)
            if add_user and len(source.entries) > 1:
                total_user_count = await get_user_count_total(
                    client, query_response, source.entries
                )
                formatted_total = format_obs_spp_count(total_user_count, query_response)
                formatted_counts_page += f"\n{formatted_total}"
            return self._format_markdown(formatted_counts_page)

    async def obs(self, ctx: Context, *args):
        """Show observation"""
        query = self._parse(" ".join(args))

        with self.inat_client.set_ctx(ctx) as client:
            try:
                query_response = await prepare_query(client, query)
            except QueryValueError as err:
                raise (ArgumentError(err))
            _check_obs_query_fields(query_response)
            if query_response.taxon:
                query_response.taxon = await client.taxa.populate(query_response.taxon)
            obs_args = query_response.obs_args()
            obs_args["reverse"] = True
            obs_args["limit"] = 1
            obs = await anext(aiter(client.observations.search(**obs_args)), None)
            if not obs:
                raise LookupError(
                    f"No observation found {query_response.obs_query_description()}"
                )

            taxon_summary = await client.observations.taxon_summary(obs.id)
            if obs.community_taxon_id and obs.community_taxon_id != obs.taxon.id:
                community_taxon = await anext(
                    aiter(client.taxa.from_ids(obs.community_taxon_id)), None
                )
                community_taxon_summary = await client.observations.taxon_summary(
                    obs.id, community=1
                )
            else:
                community_taxon = query_response.taxon
                community_taxon_summary = taxon_summary

        formatter = ObservationDisplay(
            obs,
            taxon_summary=taxon_summary,
            community_taxon=community_taxon,
            community_taxon_summary=community_taxon_summary,
            with_link=True,
        )
        response = await self._get_formatted_page(formatter)

        return self._format_markdown(response)

    async def obs_search(self, ctx: Context, *args):
        """Search for observations"""
        _args = " ".join(args) or "by me"
        query = self._parse(_args)

        with self.inat_client.set_ctx(ctx) as client:
            try:
                query_response = await prepare_query_for_search_obs(client, query)
            except QueryValueError as err:
                raise (ArgumentError(err))
            obs_args = query_response.obs_args()
            observations = client.observations.search(**obs_args)
        if not observations.count():
            raise LookupError(
                f"No observations {query_response.obs_query_description()}"
            )

        per_page = ctx.per_page
        with_index = self.format in (Format.markdown, Format.rich)
        formatter = ObservationSearchDisplay(
            with_index=with_index,
            with_links=True,
            with_summaries=True,
        )
        source = ObservationSearchSource(
            iterator=observations,
            query_response=query_response,
            formatter=formatter,
            per_page=per_page,
        )
        formatter.source = source
        ctx.page_formatter = formatter
        ctx.page_number = 0
        ctx.selected = 0
        title = formatter.format_title()
        formatted_page = await self._get_formatted_page(
            ctx.page_formatter, ctx.page_number, ctx.selected, header=title
        )
        return self._format_markdown(formatted_page)

    async def user(self, ctx: Context, user_str: str = ""):
        """Show user"""
        try:
            result = await self.run_user(
                ctx,
                user_str,
                default_user_ref=await ctx.workspace.default_user_ref(),
            )
        except (ArgumentError, LookupError) as err:
            return str(err)
        if result.display is None:
            return "Any user."
        return await self._format_user_profile(result.display)

    async def user_add(self, ctx: Context, inat_user: str = ""):
        """Add your iNat user, or change it, in the workspace database"""
        inat_user = inat_user.strip()
        if not inat_user:
            raise ArgumentError("Specify an iNat user login or iNat user id.")
        self._require_writable_workspace()
        user_scope = await self._user_scope(ctx)
        result = await self.run_user_add(ctx, user_scope, inat_user)
        self._refresh_author(ctx, result.profile)
        lines: list[str] = []
        if (
            result.previous_inat_user_id is not None
            and result.previous_inat_user_id != result.inat_user.id
        ):
            previous = result.previous_inat_user
            previous_str = (
                format_user_link(previous)
                if previous is not None
                else f"iNat user id {result.previous_inat_user_id}"
            )
            lines.append(f"Replaced: {previous_str}")
        lines.append(
            f"Added user #{user_scope[1]}: {format_user_link(result.inat_user)} "
            f"(iNat user id {result.inat_user.id})"
        )
        return self._simple_format_markdown("\n".join(lines))

    async def user_remove(self, ctx: Context, user_str: str = ""):
        """Remove a local user's iNat link from the workspace database"""
        self._require_writable_workspace()
        user_scope = await self._user_scope(ctx, user_str)
        result = await self.run_user_remove(ctx, user_scope)
        if not result.removed or result.previous_profile is None:
            return f"No stored user #{user_scope[1]}."
        self._refresh_author(ctx, None)
        profile = result.previous_profile
        removed = (
            f"iNat user id {profile.inat_user_id}"
            if profile.inat_user_id is not None
            else "no iNat user"
        )
        lines = [
            f"Removed user #{user_scope[1]}: {removed}",
            "Aliases and settings stored for that user scope were left alone.",
        ]
        return self._simple_format_markdown("\n".join(lines))

    async def user_list(self, ctx: Context):
        """List local users stored in the workspace database"""
        self._require_writable_workspace()
        profiles = await self.workspace.list_user_profiles()
        if not profiles:
            return "No stored users."
        inat_users = await self._get_inat_users(
            ctx,
            [p.inat_user_id for p in profiles if p.inat_user_id is not None],
        )
        lines: list[str] = []
        for profile in profiles:
            key = _profile_user_key(profile)
            inat_user = inat_users.get(profile.inat_user_id)
            if inat_user is not None:
                who = format_user_link(inat_user)
            elif profile.inat_user_id is not None:
                who = f"iNat user id {profile.inat_user_id}"
            else:
                who = "no iNat user"
            details = [who]
            if profile.inat_place_id is not None:
                details.append(f"place {profile.inat_place_id}")
            if profile.lang:
                details.append(f"lang {profile.lang}")
            if profile.known_all:
                details.append("known all")
            lines.append(f"#{key}: " + " · ".join(details))
        return self._simple_format_markdown("\n".join(lines))

    async def user_set(self, ctx: Context, *args):
        """Show or set your iNat settings: `user set [home|lang] [<value>|clear]`"""
        self._require_writable_workspace()
        setting = args[0].lower() if args else "all"
        value = " ".join(args[1:]).strip() if len(args) > 1 else None
        if setting in DISCORD_USER_SETTINGS:
            raise ArgumentError(
                f"`{setting}` is a Discord setting: it is not editable from the CLI."
            )
        if setting not in ("all", *CLI_USER_SETTINGS):
            raise ArgumentError(
                f"Unknown setting: {setting}. "
                f"Settings: {', '.join(CLI_USER_SETTINGS)}."
            )
        if setting == "all" and value is not None:
            raise ArgumentError(f"Specify a setting: {', '.join(CLI_USER_SETTINGS)}.")

        user_scope = await self._user_scope(ctx)
        profile = await self.workspace.get_user_profile(user_scope)
        if profile is None:
            raise LookupError(
                f"No stored user #{user_scope[1]}: "
                "add one first with `user add <login>`."
            )

        if value is not None:
            clearing = value.lower() in CLEAR_VALUES
            if setting == "home":
                changes = (
                    {"clear": ("inat_place_id",)}
                    if clearing
                    else {"inat_place_id": await self._resolve_place_id(ctx, value)}
                )
            else:
                changes = (
                    {"clear": ("lang",)}
                    if clearing
                    else {"lang": _validated_lang(value)}
                )
            result = await self.run_user_set(ctx, user_scope, **changes)
            profile = result.profile
            self._refresh_author(ctx, profile)

        return self._simple_format_markdown(
            await self._format_user_settings(ctx, profile, setting)
        )

    async def _format_user_settings(self, ctx: Context, profile, setting="all") -> str:
        """Format the portable user settings lines (`home` place and `lang`)."""
        place = None
        if setting in ("all", "home") and profile.inat_place_id:
            place = await self._get_place(ctx, profile.inat_place_id)
        return "\n".join(format_user_settings(profile, place=place, setting=setting))

    async def _get_place(self, ctx: Context, place_id: int):
        """Resolve an iNat place for display; None when it cannot be fetched."""
        with self.inat_client.set_ctx(ctx) as client:
            try:
                return await anext(aiter(client.places.from_ids(place_id)), None)
            except (HTTPError, LookupError, OSError):
                return None

    async def _resolve_place_id(self, ctx: Context, place_str: str) -> int:
        with self.inat_client.set_ctx(ctx) as client:
            place = await match_place(client, place_str)
        return place.id

    def _require_writable_workspace(self) -> None:
        """Raise unless the session's workspace can store user profiles."""
        if not hasattr(self.workspace, "upsert_user_profile"):
            raise CommandError(
                f"No workspace database at {WORKSPACE_DB_PATH}. "
                "Run `dronefly init --with-db` to create one."
            )

    @staticmethod
    def _refresh_author(ctx: Context, profile) -> None:
        """Keep the session's user defaults in step with the stored profile."""
        ctx.author.inat_user_id = profile.inat_user_id if profile else None
        ctx.author.inat_place_id = profile.inat_place_id if profile else None
        ctx.author.inat_lang = profile.lang if profile else None

    async def _user_scope(self, ctx: Context, user_str: str = "") -> ScopeKey:
        """Resolve `me`/empty or a local user reference to its user scope key."""
        reference = parse_user_reference(
            user_str,
            default_user_ref=await ctx.workspace.default_user_ref(),
        )
        key = (
            reference.local_ref
            if reference.is_me
            else normalize_user_ref(reference.raw)
        )
        key = (key or "").lstrip("#")
        if not key:
            raise ArgumentError("No default user configured; specify a user id (#1).")
        return ("user", key)

    async def _get_inat_users(self, ctx: Context, inat_user_ids: list[int]) -> dict:
        """Resolve iNat users by id for display; names are optional garnish."""
        if not inat_user_ids:
            return {}
        found = {}
        with self.inat_client.set_ctx(ctx) as client:
            try:
                async for user in aiter(client.users.from_ids(inat_user_ids)):
                    found[user.id] = user
            except (HTTPError, LookupError, OSError):
                pass
        return found

    async def _format_user_profile(
        self,
        formatter: UserDisplay,
    ):
        if self.format == Format.rich and hasattr(formatter, "format_rich"):
            return formatter.format_rich(console=self.console)

        markdown_text = await self._get_formatted_page(formatter)
        return self._simple_format_markdown(markdown_text)
