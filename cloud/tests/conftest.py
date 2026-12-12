from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest


TEST_ROOT = Path(tempfile.mkdtemp(prefix="declassify-test-"))
TEST_DB = TEST_ROOT / "aegis-test.db"
os.environ["AEGIS_DATABASE_PATH"] = str(TEST_DB)
os.environ["AEGIS_ENV"] = "demo"
os.environ["AEGIS_DEMO_MODE"] = "true"
os.environ["AEGIS_SECURE_COOKIES"] = "false"


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_workspace():
    yield
    shutil.rmtree(TEST_ROOT, ignore_errors=True)

