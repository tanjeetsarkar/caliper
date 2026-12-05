from pathlib import Path

import pytest

from app.core.errors import ModelValidationError
from app.semantic.loader import SemanticLoader


def test_startup_rejects_model_without_security(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "orders.yaml").write_text(
        """
model:
  name: orders
  owner: Data
  grain: one row per order
  sql_table: orders
  dimensions: []
  metrics: []
""",
        encoding="utf-8",
    )
    (tmp_path / "glossary.yaml").write_text("terms: []\n", encoding="utf-8")
    with pytest.raises(ModelValidationError, match="security"):
        SemanticLoader(tmp_path).load()


def test_startup_rejects_unknown_metric_glossary_reference(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "orders.yaml").write_text(
        """
model:
  name: orders
  owner: Data
  grain: one row per order
  sql_table: orders
  security:
    require_tenant_isolation: true
    tenant_column: tenant_id
  metrics:
    - name: revenue
      type: sum
      sql: orders.amount
      terminology:
        glossary_refs: [missing_term]
""",
        encoding="utf-8",
    )
    (tmp_path / "glossary.yaml").write_text("terms: []\n", encoding="utf-8")
    with pytest.raises(ModelValidationError, match="missing_term"):
        SemanticLoader(tmp_path).load()
