import pytest

from app.core.errors import UnsafeFanOutError
from app.semantic.graph import validate_join_path


def test_blocks_unsafe_one_to_many_join() -> None:
    model = {
        "joins": [
            {"name": "line_items", "relationship": "one_to_many"},
            {"name": "safe_dimension", "relationship": "many_to_one"},
        ]
    }
    with pytest.raises(UnsafeFanOutError):
        validate_join_path(model, ["line_items"])
    validate_join_path(model, ["safe_dimension"])
