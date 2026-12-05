from pathlib import Path

import pytest

from app.adapters.duckdb_adapter import DuckDBAdapter
from app.scripts.seed_local_data import seed
from app.semantic.loader import SemanticLoader

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def semantic_loader() -> SemanticLoader:
    return SemanticLoader(ROOT / "semantic_models").load()


@pytest.fixture(scope="session")
def seeded_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    database_path = tmp_path_factory.mktemp("warehouse") / "caliper.duckdb"
    seed(database_path)
    return database_path


@pytest.fixture
def warehouse(seeded_database: Path) -> DuckDBAdapter:
    adapter = DuckDBAdapter(seeded_database, read_only=True)
    yield adapter
    adapter.close()
