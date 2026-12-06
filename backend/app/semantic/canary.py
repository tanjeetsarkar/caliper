import logging
from collections.abc import Callable
from typing import Any

import duckdb

from app.core.contracts import QueryIntent, SecurityContext
from app.core.errors import ModelValidationError, PolicyViolation, UnknownSemanticFieldError
from app.semantic.compiler import SemanticCompiler
from app.semantic.loader import SemanticLoader

logger = logging.getLogger(__name__)


def run_security_canaries(semantic: SemanticLoader) -> dict[str, bool]:
    model = semantic.get_model("orders")
    if model["model"]["sql_table"] != "fct_orders":
        raise ModelValidationError("The synthetic canary requires the standard orders source")
    compiler = SemanticCompiler()
    left = SecurityContext(subject="canary", tenant_id="__caliper_canary_a")
    right = SecurityContext(subject="canary", tenant_id="__caliper_canary_b")
    unmasked = left.model_copy(update={"scopes": frozenset({"pii:unmask"})})

    with duckdb.connect(":memory:") as connection:
        connection.execute(
            """
            CREATE TABLE fct_orders (
                tenant_id VARCHAR, order_id BIGINT, amount DECIMAL(18, 2),
                customer_email VARCHAR, account_number VARCHAR, org_unit_id VARCHAR,
                region VARCHAR, channel VARCHAR, order_date DATE
            )
            """
        )
        connection.execute(
            """
            INSERT INTO fct_orders VALUES
                ('__caliper_canary_a', 1, 10, 'a@example.invalid', 'A', 'A', 'north', 'web',
                 DATE '2025-01-01'),
                ('__caliper_canary_b', 2, 20, 'b@example.invalid', 'B', 'B', 'south', 'web',
                 DATE '2025-01-01')
            """
        )

        def execute(intent: QueryIntent, context: SecurityContext) -> list[tuple[Any, ...]]:
            compiled = compiler.compile(model, intent, context)
            return connection.execute(compiled.sql, compiled.parameters).fetchall()

        count = QueryIntent(model="orders", metrics=["order_count"])
        masked = QueryIntent(
            model="orders", metrics=["order_count"], dimensions=[{"name": "customer_email"}]
        )
        filtered = QueryIntent(
            model="orders",
            metrics=["order_count"],
            filters=[{"dimension": "customer_email", "operator": "eq", "values": ["a"]}],
        )

        def masked_filter_blocked() -> bool:
            try:
                compiler.compile(model, filtered, left)
            except PolicyViolation:
                return True
            return False

        checks: dict[str, Callable[[], bool]] = {
            "tenant_isolation": lambda: execute(count, left) == [(1,)]
            and execute(count, right) == [(1,)],
            "masking": lambda: execute(masked, left) == [("***", 1)],
            "authorized_unmask": lambda: execute(masked, unmasked) == [("a@example.invalid", 1)],
            "masked_filter_blocked": masked_filter_blocked,
        }
        results: dict[str, bool] = {}
        for name, check in checks.items():
            try:
                results[name] = check()
            except (
                duckdb.Error,
                ModelValidationError,
                PolicyViolation,
                UnknownSemanticFieldError,
                ValueError,
            ) as exc:
                logger.warning("Security canary %s failed: %s", name, exc)
                results[name] = False
        return results
