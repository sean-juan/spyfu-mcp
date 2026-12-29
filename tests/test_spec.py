"""Our endpoint list against SpyFu's own published API description.

SpyFu's files are not kept in this repository. This test uses a copy already
on disk (SPYFU_SPEC_DIR, or .spyfu-spec/ from an earlier run) and otherwise
downloads the pinned commit. With no copy and no network it is skipped; the
"Spec drift" workflow runs it against SpyFu's latest files every week.
"""

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_script():
    spec = importlib.util.spec_from_file_location("check_spec", ROOT / "scripts" / "check_spec.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _spec_folder(check_spec):
    if os.getenv("SPYFU_SPEC_DIR"):
        return Path(os.environ["SPYFU_SPEC_DIR"])
    try:
        return check_spec.download(check_spec.PINNED_REF, ROOT / ".spyfu-spec")
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"SpyFu's description files are not available ({type(error).__name__})")


def test_every_endpoint_and_parameter_we_use_is_in_spyfus_description():
    check_spec = _load_script()
    described = check_spec.load(_spec_folder(check_spec))
    assert check_spec.compare(described) == []


def test_the_check_notices_a_renamed_parameter_and_a_removed_endpoint():
    check_spec = _load_script()
    described = check_spec.load(_spec_folder(check_spec))
    path = next(p for p in described if p.lower().endswith("/v2/seo/getseokeywords"))
    described[path]["searchKind"] = described[path].pop("searchType")
    del described[next(p for p in described if p.endswith("/getLiveSeoStats"))]
    problems = check_spec.compare(described)
    assert any("has no parameter 'searchType'" in p for p in problems)
    assert any("requires 'searchKind'" in p for p in problems)
    assert any("no longer lists /serp_api/v2/seo/getLiveSeoStats" in p for p in problems)
