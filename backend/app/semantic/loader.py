import hashlib
import re
from pathlib import Path
from typing import Any

import yaml

from app.core.errors import ModelValidationError


def semantic_version_for_files(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return f"sha256:{digest.hexdigest()}"


class SemanticLoader:
    def __init__(self, semantic_dir: str | Path) -> None:
        self.root = Path(semantic_dir).resolve()
        self.models: dict[str, dict[str, Any]] = {}
        self.documents: dict[str, dict[str, Any]] = {}
        self.model_paths: dict[str, str] = {}
        self.source_files: dict[str, bytes] = {}
        self.glossary: dict[str, Any] = {}
        self.semantic_version = ""

    def load(self) -> "SemanticLoader":
        model_dir = self.root / "models"
        if not model_dir.is_dir():
            raise ModelValidationError(f"semantic model directory not found: {model_dir}")
        model_files = sorted(model_dir.glob("*.yaml"))
        if not model_files:
            raise ModelValidationError(f"no semantic model YAML files found in {model_dir}")
        self.source_files = {}
        self.documents = {}
        self.model_paths = {}
        loaded: dict[str, dict[str, Any]] = {}
        for path in model_files:
            content = self._read_yaml(path)
            model_config = content.get("model")
            if not isinstance(model_config, dict):
                raise ModelValidationError(f"{path.name}: missing model mapping")
            name = model_config.get("name")
            if not isinstance(name, str) or not name:
                raise ModelValidationError(f"{path.name}: model.name is required")
            if name in loaded:
                raise ModelValidationError(f"duplicate semantic model name: {name}")
            self._validate_model(path.name, content)
            normalized = {
                "model": model_config,
                "security": model_config.get("security"),
                "dimensions": model_config.get("dimensions", []),
                "metrics": model_config.get("metrics", []),
                "joins": model_config.get("joins", []),
            }
            loaded[name] = normalized
            self.documents[name] = content
            self.model_paths[name] = path.relative_to(self.root).as_posix()
        glossary_path = self.root / "glossary.yaml"
        self.glossary = self._read_yaml(glossary_path)
        if not isinstance(self.glossary.get("terms"), list):
            raise ModelValidationError("glossary.yaml must define a terms list")
        term_ids: set[str] = set()
        for term in self.glossary["terms"]:
            if not isinstance(term, dict) or not all(
                isinstance(term.get(key), str) and term[key] for key in ("id", "label", "owner")
            ):
                raise ModelValidationError("each glossary term requires id, label, and owner")
            if term["id"] in term_ids:
                raise ModelValidationError(f"duplicate glossary term id: {term['id']}")
            audiences = term.get("audiences")
            if not isinstance(audiences, dict) or not all(
                isinstance(audiences.get(audience), str)
                for audience in ("stakeholder", "analyst", "developer")
            ):
                raise ModelValidationError(
                    f"glossary term {term['id']} requires all three audience definitions"
                )
            term_ids.add(term["id"])
        for model_name, model in loaded.items():
            for metric in model["metrics"]:
                terminology = metric.get("terminology", {})
                if not isinstance(terminology, dict):
                    raise ModelValidationError(
                        f"{model_name}.{metric['name']}: terminology must be a mapping"
                    )
                refs = terminology.get("glossary_refs", [])
                if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
                    raise ModelValidationError(
                        f"{model_name}.{metric['name']}: glossary_refs must be a list of strings"
                    )
                unknown = sorted(set(refs) - term_ids)
                if unknown:
                    raise ModelValidationError(
                        f"{model_name}.{metric['name']}: "
                        f"unknown glossary terms: {', '.join(unknown)}"
                    )
        self.models = loaded
        self.semantic_version = self._semantic_sha()
        return self

    def _read_source(self, path: Path) -> bytes:
        if not path.resolve().is_relative_to(self.root):
            raise ModelValidationError(f"semantic file is outside the bundle: {path}")
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise ModelValidationError(f"cannot load semantic file {path}: {exc}") from exc
        self.source_files[path.relative_to(self.root).as_posix()] = content
        return content

    def _read_yaml(self, path: Path) -> dict[str, Any]:
        try:
            document = yaml.safe_load(self._read_source(path).decode("utf-8"))
        except (UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ModelValidationError(f"cannot load semantic YAML {path}: {exc}") from exc
        if not isinstance(document, dict):
            raise ModelValidationError(f"{path}: YAML root must be a mapping")
        return document

    @staticmethod
    def _validate_model(filename: str, document: dict[str, Any]) -> None:
        model = document["model"]
        if not isinstance(model.get("security"), dict):
            raise ModelValidationError(f"{filename}: model.security is required")
        security = model["security"]
        tenant_isolation = security.get("require_tenant_isolation")
        if not isinstance(tenant_isolation, bool):
            raise ModelValidationError(
                f"{filename}: security.require_tenant_isolation must be a boolean"
            )
        tenant_column = security.get("tenant_column")
        if tenant_isolation and (
            not isinstance(tenant_column, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tenant_column)
        ):
            raise ModelValidationError(f"{filename}: tenant_column required for tenant isolation")
        for key in ("owner", "grain", "sql_table"):
            if not model.get(key):
                raise ModelValidationError(f"{filename}: model.{key} is required")
        if not isinstance(model.get("sql_table"), str) or not all(
            re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part) for part in model["sql_table"].split(".")
        ):
            raise ModelValidationError(f"{filename}: model.sql_table must be an identifier")
        if not isinstance(model.get("dimensions", []), list):
            raise ModelValidationError(f"{filename}: dimensions must be a list")
        if not isinstance(model.get("metrics", []), list):
            raise ModelValidationError(f"{filename}: metrics must be a list")
        policies = security.get("rls_policies", [])
        if not isinstance(policies, list):
            raise ModelValidationError(f"{filename}: security.rls_policies must be a list")
        for policy in policies:
            if not isinstance(policy, dict) or not isinstance(policy.get("name"), str):
                raise ModelValidationError(f"{filename}: each RLS policy requires a name")
            roles = policy.get("applies_to_roles")
            if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
                raise ModelValidationError(
                    f"{filename}: RLS applies_to_roles must be a list of strings"
                )
            if not isinstance(policy.get("sql_predicate"), str):
                raise ModelValidationError(f"{filename}: RLS policy requires sql_predicate")
        masked_columns = security.get("masked_columns", [])
        if not isinstance(masked_columns, list) or not all(
            isinstance(column, str) for column in masked_columns
        ):
            raise ModelValidationError(f"{filename}: security.masked_columns must be a list")
        dimension_names: set[str] = set()
        for dimension in model.get("dimensions", []):
            if not isinstance(dimension, dict) or not isinstance(dimension.get("name"), str):
                raise ModelValidationError(f"{filename}: each dimension requires a name")
            if dimension["name"] in dimension_names:
                raise ModelValidationError(
                    f"{filename}: duplicate dimension name {dimension['name']}"
                )
            if not isinstance(dimension.get("sql"), str):
                raise ModelValidationError(
                    f"{filename}: dimension {dimension['name']} requires a SQL expression"
                )
            dimension_names.add(dimension["name"])
        metric_names: set[str] = set()
        for metric in model.get("metrics", []):
            if not isinstance(metric, dict) or not isinstance(metric.get("name"), str):
                raise ModelValidationError(f"{filename}: each metric requires a name")
            if metric["name"] in metric_names:
                raise ModelValidationError(f"{filename}: duplicate metric name {metric['name']}")
            metric_names.add(metric["name"])
            if metric.get("type") not in {
                "sum",
                "count",
                "count_distinct",
                "avg",
                "derived",
                "locked_ratio",
            }:
                raise ModelValidationError(
                    f"{filename}: unsupported metric type for {metric['name']}"
                )
            if metric.get("type") == "derived" and not isinstance(metric.get("sql"), str):
                raise ModelValidationError(
                    f"{filename}: derived metric {metric['name']} requires sql"
                )
            if metric.get("type") == "locked_ratio":
                if metric.get("denominator_scope") not in {
                    "origin_cohort_base",
                    "active_period_base",
                }:
                    raise ModelValidationError(
                        f"{filename}: locked_ratio {metric.get('name')} has "
                        "invalid denominator_scope"
                    )
                for key in ("numerator_sql", "denominator_sql", "denominator_count_sql"):
                    if not isinstance(metric.get(key), str):
                        raise ModelValidationError(
                            f"{filename}: locked_ratio {metric['name']} requires {key}"
                        )

    def _semantic_sha(self) -> str:
        project = self.root / "project.yaml"
        if project.is_file():
            self._read_source(project)
        return semantic_version_for_files(self.source_files)

    def get_model(self, name: str) -> dict[str, Any]:
        try:
            return self.models[name]
        except KeyError as exc:
            raise ModelValidationError(f"unknown semantic model: {name}") from exc
