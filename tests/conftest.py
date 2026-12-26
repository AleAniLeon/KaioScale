"""
Pytest isolation fixture for KaioScale:
  - Redirects `KAIOSCALE_DATA_DIR` to an isolated temporary directory for the entire test session
    so UI/CFD/OTA tests NEVER overwrite the user's real `%LOCALAPPDATA%\\KaioScale\\ui_settings.json`,
    caches, or logs.
"""
from __future__ import annotations

import os
import tempfile
import shutil
import pytest


@pytest.fixture(scope="session", autouse=True)
def _isolate_kaioscale_user_data_dir():
    prev = os.environ.get("KAIOSCALE_DATA_DIR")
    tmp_dir = tempfile.mkdtemp(prefix="kaioscale_pytest_data_")
    os.environ["KAIOSCALE_DATA_DIR"] = tmp_dir
    try:
        yield tmp_dir
    finally:
        if prev is None:
            os.environ.pop("KAIOSCALE_DATA_DIR", None)
        else:
            os.environ["KAIOSCALE_DATA_DIR"] = prev
        shutil.rmtree(tmp_dir, ignore_errors=True)
