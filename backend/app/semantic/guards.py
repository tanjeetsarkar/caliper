from typing import Any

from app.core.contracts import QueryIntent, UXWarning


def grain_warnings(model: dict[str, Any], intent: QueryIntent) -> list[UXWarning]:
    guarded = model.get("security", {}).get("mandatory_grain_guards", [])
    requested = {dimension.name for dimension in intent.dimensions}
    requested.update(filter_item.dimension for filter_item in intent.filters)
    warnings: list[UXWarning] = []
    for guard in guarded:
        if guard.get("dimension") not in requested:
            warnings.append(
                UXWarning(
                    code="GRAIN_MIX_WARNING",
                    severity="warning",
                    message=str(guard.get("warning", "Query may mix incompatible grains.")),
                )
            )
    return warnings


def check_sample_size(
    metric: dict[str, Any], rows: list[dict[str, Any]], count_column: str
) -> list[UXWarning]:
    threshold = metric.get("min_sample_size_threshold")
    if not isinstance(threshold, int):
        return []
    low_count = sum(1 for row in rows if row.get(count_column, 0) < threshold)
    if low_count == 0:
        return []
    return [
        UXWarning(
            code="LOW_SAMPLE_SIZE",
            severity="info",
            message=f"{low_count} cohort point(s) have fewer than {threshold} records.",
        )
    ]
