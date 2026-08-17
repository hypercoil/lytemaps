# -*- coding: utf-8 -*-
"""
Unit tests for OSF interfaces
"""

from importlib.resources import files


def resource_filename(package: str, resource: str) -> str:
    """Back-compat shim for the test file's legacy
    pkg_resources.resource_filename calls; mirrors the Phase 0
    fix applied to the source modules."""
    return str(files(package).joinpath(resource))

import pytest

from lytemaps.datasets import _osf


@pytest.mark.xfail
def test_parse_filename():
    assert False


@pytest.mark.xfail
def test_parse_fname_list():
    assert False


def test_parse_json():
    # osf.json retired to osf-legacy.json in M5 (kept one release);
    # _osf's pure JSON helpers still parse the legacy layout.
    osf = resource_filename('lytemaps', 'datasets/data/osf-legacy.json')
    out = _osf.parse_json(osf)
    assert isinstance(out, list) and all(isinstance(i, dict) for i in out)


@pytest.mark.xfail
def test_write_json():
    assert False


@pytest.mark.xfail
def test_complete_json():
    assert False


@pytest.mark.xfail
def test_check_missing_keys():
    assert False


@pytest.mark.xfail
def test_generate_auto_keys():
    assert False


@pytest.mark.xfail
def test_clean_minimal_keys():
    assert False


@pytest.mark.xfail
def test_get_url():
    assert False


@pytest.mark.xfail
def test_generate_release_json():
    assert False
