import duckdb
import pytest

from app.adapters.registry import WarehouseRegistry, env_var_for
from app.core.errors import ModelValidationError


def test_connection_variable_names_follow_the_data_source_name() -> None:
    assert env_var_for("primary_warehouse") == "CALIPER_DS_PRIMARY_WAREHOUSE_URL"
    assert env_var_for("sales-db") == "CALIPER_DS_SALES_DB_URL"


@pytest.mark.asyncio
async def test_duckdb_url_with_an_absolute_path_is_used(tmp_path) -> None:
    database = tmp_path / "warehouse.duckdb"
    duckdb.connect(str(database)).close()
    registry = WarehouseRegistry(
        duckdb_path="/does/not/exist.duckdb",
        env={"CALIPER_DS_MAIN_URL": f"duckdb://{database}"},
    )
    try:
        adapter = await registry.adapter_for("main", {"adapter": "duckdb"})
        assert await adapter.execute_cancellable("SELECT 1 AS ok", {})
    finally:
        await registry.close()


@pytest.mark.asyncio
async def test_postgres_source_without_a_url_names_the_missing_variable() -> None:
    registry = WarehouseRegistry(duckdb_path="unused", env={})
    with pytest.raises(ModelValidationError, match="CALIPER_DS_SALES_URL"):
        await registry.adapter_for("sales", {"adapter": "postgres"})
