# -*- coding: utf-8 -*-
"""
``python -m tools.deposit <subcommand>`` — the data-host migration CLI.

Five host-agnostic subcommands replace the dead Heroku upload service:

    stage           reorganise a source into a deposit-ready tpl-* tree
    checksum        emit the dual-hash registry + mirror index
    push-dataverse  deposit to Harvard Dataverse (primary)   [auth]
    mirror-zenodo   mirror to Zenodo                          [auth]
    verify          pooch-round-trip both DOIs against the registry
    build-index     bake the shipped in-package index (M4)

``stage`` / ``checksum`` are pure-local. The ``[auth]`` commands read host
tokens from the environment and never run without ``--dry-run`` unless a
token is present — the actual auth-gated uploads are the maintainer's to
run (M3).
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from . import (
    build_package_index,
    checksum,
    mirror_zenodo,
    push_dataverse,
    stage,
    verify,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="deposit",
        description="lytemaps data-host migration tooling (M1+).",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    for mod, name in [
        (stage, "stage"),
        (checksum, "checksum"),
        (push_dataverse, "push-dataverse"),
        (mirror_zenodo, "mirror-zenodo"),
        (verify, "verify"),
        (build_package_index, "build-index"),
    ]:
        mod.add_parser(sub.add_parser(name, help=mod.__doc__ or name))
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
