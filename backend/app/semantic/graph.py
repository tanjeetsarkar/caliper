from typing import Any

from app.core.errors import UnknownSemanticFieldError, UnsafeFanOutError


def validate_join_path(model: dict[str, Any], requested_joins: list[str]) -> None:
    joins = {join["name"]: join for join in model.get("joins", [])}
    for join_name in requested_joins:
        if join_name not in joins:
            raise UnknownSemanticFieldError(f"unknown join: {join_name}")
        join = joins[join_name]
        relationship = join.get("relationship", join.get("type"))
        if relationship == "one_to_many" and not join.get("fanout_safe", False):
            raise UnsafeFanOutError(f"join {join_name} creates an unsafe one-to-many fan-out")
