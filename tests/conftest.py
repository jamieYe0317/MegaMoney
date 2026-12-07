import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Point the database at a throwaway folder before src.store is imported.
os.environ["MEGAMONEY_DATA"] = tempfile.mkdtemp(prefix="megamoney-test-")

from tests.fixture import make_user  # noqa: E402


@pytest.fixture
def today() -> date:
    return date.today()


@pytest.fixture
def user(today) -> dict:
    return make_user(today)
