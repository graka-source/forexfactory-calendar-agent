import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def feed_rows() -> list[dict]:
    return json.loads((FIXTURES / "feed_sample.json").read_text(encoding="utf-8"))


@pytest.fixture
def calendar_html() -> str:
    return (FIXTURES / "calendar_sample.html").read_text(encoding="utf-8")


@pytest.fixture
def detail_payload() -> str:
    return (FIXTURES / "detail_sample.json").read_text(encoding="utf-8")
