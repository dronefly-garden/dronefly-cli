# Dronefly command-line client

Part of the [Dronefly Project](https://github.com/dronefly-garden), developed and
maintained by the Dronefly Project team.

The dronefly-cli command-line client provides a standalone text user
interface that can perform a usable subset of Dronefly Discord bot's
capabilities, built solely with Dronefly core.

# Installation

The 0.7 series is in development and is published as pre-releases (`0.7.1.dev1`
today); installing it gives you the current work rather than an old stable
release. There is no API or data compatibility promise until 0.7.1.

With pip:

```sh
$ pip install dronefly-cli
```

With uv:

1. First install `uv`: https://docs.astral.sh/uv
2. Run it with `uvx`:

```sh
$ uvx --prerelease=allow --from dronefly-cli dronefly
```

`uvx` needs `--prerelease=allow` (and so does `uv pip compile`) because uv is
stricter than pip about the pre-release dependency pin inside the package;
`pip install` and `uv pip install` need no flag. The pre-0.7 stable releases
were removed from PyPI so that a plain install resolves the current work.

To run it from a checkout of the Dronefly workspace instead, use the shared
virtualenv: from a `dronefly` checkout, `../dronefly/setup.sh cli` (same arguments
as `dronefly`; `../dronefly/setup.sh cli --help` lists them).

If all went well, it will fetch any dependencies, initialize the environment,
and run the `dronefly` cli. You should arrive at a Dronefly `(=)` prompt where
you can test it with the `taxon` command to look up taxa by name. For example:

$\tt\textcolor{gold}{(=)}$ taxon picoides pubescens  \
[*Dryobates pubescens* (Downy Woodpecker)](https://www.inaturalist.org/taxa/792988-Dryobates-pubescens) (~~Picoides pubescens~~)  \
is a species with [98,638](https://www.inaturalist.org/observations?taxon_id=792988) observations in: 

> Animalia >  \
> Chordata > Vertebrata >  \
> Aves >  \
> Piciformes >  \
> Picidae > Dryobates

$\tt\textcolor{gold}{(=)}$ quit

# Configuration

`dronefly init --with-db` creates the workspace the CLI runs on, under your user
config and data directories (`~/.config/dronefly/workspace.toml` and
`~/.local/share/dronefly-core/workspace.db` on Linux):

```sh
$ dronefly init --with-db --inat-user-id 545640 --inat-place-id 6853
```

- `workspace.toml` is a human-authored, read-only seed/overlay; `workspace.db` is the
  schema v5 SQLite workspace (SQLite takes precedence over the TOML).
- Your iNat user and home place live in that database, as they do in the Discord bot:

```sh
(=) user add benarmstrong       # link your iNat user (login or iNat user id)
(=) user                        # show your profile, with member badge if applicable
(=) user list                   # local users stored in the workspace
(=) user remove                 # unlink your iNat user (aliases/settings are kept)
(=) user set                    # show your iNat settings
(=) user set lang fr            # preferred language for common names (`clear` to unset)
(=) user set home "Nova Scotia" # your home place, by name, id or alias
(=) user set home 6853
```

`user set` covers the iNat settings only: `home` (place) and `lang`. The Discord
settings on the same stored profile (`known`, `server`) are deliberately not
editable from the CLI - use a `sqlite3` client on the database if you really need
to, and note that pointing the CLI at a bot's own `workspace.db` writes to live
bot data.

Without a database the CLI still reads taxa, observations and user profiles, but
nothing is stored, and `user add`/`user remove`/`user list`/`user set` tell you to
run `dronefly init --with-db` first.

You can still override the session's defaults with the `INAT_PLACE_ID` and
`INAT_USER_ID` environment variables.

For example, with `INAT_PLACE_ID=6853`, the taxon command shows introduction means for the configured place, Nova Scotia.

On Windows, run it in [Windows Terminal](https://github.com/microsoft/terminal) for the best results, as it supports all of the rich formatting: clickable links, italics, strikethrough, and colour. This is a screenshot produced on a development workstation:

![image](https://user-images.githubusercontent.com/1204376/216164744-b11f307c-70b7-44db-b220-c379f6334abc.png)

# Related packages

## Dronefly core

The [dronefly-core](https://github.com/dronefly-garden/dronefly-core) package
provides the platform-agnostic domain models, iNaturalist services, and
persistence for the Dronefly Project.

## Dronefly Discord bot

Dronefly Discord bot brings [iNaturalist](https://www.inaturalist.org) taxa,
observations, and other data from the site into conversations on the
[Discord](https://discord.com) chat platform.
