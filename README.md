# Dronefly command-line client

Part of the [Dronefly Project](https://github.com/dronefly-garden), developed and
maintained by the Dronefly Project team.

The dronefly-cli command-line client provides a standalone text user
interface that can perform a usable subset of Dronefly Discord bot's
capabilities, built solely with Dronefly core.

# Installation

The 0.7 series is in development and is published as pre-releases (`0.7.0.dev3`
today); installing it gives you the current work rather than an old stable
release. There is no API or data compatibility promise until 0.7.0.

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

There is no config storage yet. You can provide the default user with `User.inat_place_id` and `User.inat_user_id` values by setting the corresponding `INAT_PLACE_ID` and `INAT_USER_ID` environment variables.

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
