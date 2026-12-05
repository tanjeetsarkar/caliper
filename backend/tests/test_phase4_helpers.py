from decimal import Decimal

from app.api.v1.phase4 import _csv_cell
from app.router.executor import _json_value


def test_csv_cells_neutralize_formula_strings_without_altering_numbers() -> None:
    assert _csv_cell("  =1+1") == "'  =1+1"
    assert _csv_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert _csv_cell(-42) == "-42"
    assert _csv_cell(Decimal("-42.25")) == "-42.25"


def test_reconciliation_can_preserve_warehouse_decimal_precision() -> None:
    value = Decimal("12345678901234567890.123456")

    assert _json_value(value, preserve_decimal=True) == "12345678901234567890.123456"
