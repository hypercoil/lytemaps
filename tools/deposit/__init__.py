# -*- coding: utf-8 -*-
"""
Dev-only deposit tooling for the lytemaps data-host migration.

This package is **not** shipped in the wheel. It is run by the maintainer
to (M0) snapshot the legacy OSF corpus, and later to stage, checksum, and
deposit that corpus to Harvard Dataverse + Zenodo, producing the in-package
index artefacts the shipped ``lytemaps`` package consumes.

See ``MIGRATION_IMPLEMENTATION.md`` for the phase plan.
"""
