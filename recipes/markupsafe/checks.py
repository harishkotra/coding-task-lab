import json
from pathlib import Path

import markupsafe
from markupsafe import Markup
import pytest


SEED = json.loads(Path(__file__).with_suffix(".json").read_text())["seed"]


@pytest.fixture(autouse=True)
def _mod():
    """Use the package's default backend for these additional checks."""


def test_escapes_ordinary_text():
    label = f"Team {SEED}"
    values = (word for word in (f"{label} & Friends", "<Guest>"))
    result = markupsafe.join_escaped(" / ", values)
    assert isinstance(result, Markup)
    assert result == f"{label} &amp; Friends / &lt;Guest&gt;"


def test_preserves_existing_markup():
    assert markupsafe.join_escaped(" ", [Markup("<b>OK</b>"), "done"]) == "<b>OK</b> done"


def test_escapes_plain_separator():
    assert markupsafe.join_escaped("&", ["A", "B"]) == "A&amp;B"


def test_preserves_markup_separator():
    assert markupsafe.join_escaped(Markup("<br>"), ["A", "B"]) == "A<br>B"


def test_empty_input_is_markup():
    result = markupsafe.join_escaped("&", iter(()))
    assert isinstance(result, Markup)
    assert result == ""
