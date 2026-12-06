from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AppRole = Literal["viewer", "analyst", "steward", "admin"]
APP_ROLES: tuple[AppRole, ...] = ("viewer", "analyst", "steward", "admin")


class SecurityContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    subject: str = Field(min_length=1, max_length=128)
    tenant_id: str = Field(min_length=1, max_length=128)
    app_role: AppRole = "viewer"
    display_name: str | None = None
    roles: frozenset[str] = frozenset()
    allowed_org_units: frozenset[str] = frozenset()
    scopes: frozenset[str] = frozenset()
    expires_at: datetime | None = None

    @field_validator("tenant_id")
    @classmethod
    def reject_blank_tenant(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("tenant_id cannot be blank")
        return value

    @property
    def can_unmask_pii(self) -> bool:
        return "pii:unmask" in self.scopes


class QueryDimension(BaseModel):
    name: str
    granularity: str | None = None


class QueryFilter(BaseModel):
    dimension: str
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in"]
    values: list[str | int | float | bool | date]

    @model_validator(mode="after")
    def validate_values(self) -> "QueryFilter":
        if not self.values:
            raise ValueError("filter values cannot be empty")
        if self.operator != "in" and len(self.values) != 1:
            raise ValueError("scalar filter operators require exactly one value")
        return self


class TimeRange(BaseModel):
    dimension: str
    timezone: str = "UTC"
    preset: (
        Literal["last_7_days", "last_30_days", "last_12_months", "this_month", "last_month"] | None
    ) = None
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_range(self) -> "TimeRange":
        if self.preset is None and (self.start_date is None or self.end_date is None):
            raise ValueError("time_range requires a preset or both start_date and end_date")
        if self.preset is not None and (self.start_date is not None or self.end_date is not None):
            raise ValueError("time_range cannot combine a preset with explicit dates")
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.end_date <= self.start_date
        ):
            raise ValueError("time_range end_date must be after start_date")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown time zone: {self.timezone}") from exc
        return self

    def resolve(self, today: date | None = None) -> tuple[date, date]:
        if self.start_date is not None and self.end_date is not None:
            return self.start_date, self.end_date
        local_today = today or datetime.now(ZoneInfo(self.timezone)).date()
        if self.preset == "last_7_days":
            return local_today - timedelta(days=7), local_today + timedelta(days=1)
        if self.preset == "last_30_days":
            return local_today - timedelta(days=30), local_today + timedelta(days=1)
        if self.preset == "last_12_months":
            return _subtract_months(local_today, 12), local_today + timedelta(days=1)
        month_start = local_today.replace(day=1)
        if self.preset == "this_month":
            return month_start, local_today + timedelta(days=1)
        if self.preset == "last_month":
            previous_start = _subtract_months(month_start, 1)
            return previous_start, month_start
        raise ValueError("time_range must include a preset or explicit dates")


def _subtract_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 - months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


class ComparisonOptions(BaseModel):
    enabled: bool = False
    mode: Literal["previous_period"] = "previous_period"


class QueryOrderBy(BaseModel):
    field: str
    direction: Literal["asc", "desc"] = "asc"


class QueryExecutionOptions(BaseModel):
    allow_stale_cache: bool = True
    priority: Literal["interactive", "background"] = "interactive"
    timeout_ms: int = Field(default=15000, ge=1, le=120000)

    @model_validator(mode="after")
    def validate_interactive_timeout(self) -> "QueryExecutionOptions":
        if self.priority == "interactive" and self.timeout_ms > 15000:
            raise ValueError("interactive queries have a 15000 ms timeout limit")
        return self


class QueryIntent(BaseModel):
    client_request_id: str | None = Field(default=None, min_length=1, max_length=128)
    source_surface: str = Field(default="api", min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    metrics: list[str] = Field(min_length=1)
    dimensions: list[QueryDimension] = Field(default_factory=list)
    time_range: TimeRange | None = None
    comparison: ComparisonOptions = Field(default_factory=ComparisonOptions)
    filters: list[QueryFilter] = Field(default_factory=list)
    order_by: list[QueryOrderBy] = Field(default_factory=list)
    as_of_date: date | None = None
    limit: int = Field(default=2000, ge=1, le=10000)
    execution_options: QueryExecutionOptions = Field(default_factory=QueryExecutionOptions)

    @model_validator(mode="after")
    def validate_comparison(self) -> "QueryIntent":
        if self.comparison.enabled and self.time_range is None:
            raise ValueError("period comparison requires an explicit time_range")
        return self


class UXWarning(BaseModel):
    code: str
    severity: Literal["info", "warning"]
    message: str


class RatioParts(BaseModel):
    numerator_col: str
    denominator_col: str
    sample_size_col: str
    min_sample_size_threshold: int | None = None


class ResultColumn(BaseModel):
    name: str
    type: str
    label: str | None = None
    format: str | None = None
    direction: Literal["higher_is_better", "lower_is_better"] | None = None
    ratio_parts: RatioParts | None = None


QueryValue = str | int | float | bool | None


class QueryData(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    schema_: list[ResultColumn] = Field(alias="schema")
    columns: dict[str, list[QueryValue]]
    row_count: int = Field(ge=0)
    truncated: bool = False

    @model_validator(mode="after")
    def validate_columns(self) -> "QueryData":
        names = [column.name for column in self.schema_]
        if len(set(names)) != len(names) or set(names) != set(self.columns):
            raise ValueError("schema and data columns must have the same unique names")
        if any(len(values) != self.row_count for values in self.columns.values()):
            raise ValueError("each data column must contain row_count values")
        return self


class MetricDefinition(BaseModel):
    name: str
    label: str
    stakeholder_summary: str
    analyst_guidance: str | None = None
    formula_human: str | None = None
    glossary_refs: list[str] = Field(default_factory=list)


class Provenance(BaseModel):
    certification_tier: str
    semantic_version: str
    model_owner: str
    as_of_date_applied: date | None = None
    data_freshness_at: datetime | None = None
    freshness_generation: str
    freshness_status: Literal["fresh", "stale", "unknown"]
    cache_status: Literal["hit_fresh", "hit_stale", "miss", "coalesced"]
    served_via_rollup: bool = False
    execution_ms: float = Field(ge=0)
    applied_security_policies: list[str] = Field(default_factory=list)
    masked_columns_active: list[str] = Field(default_factory=list)
    metric_definitions: list[MetricDefinition] = Field(default_factory=list)
    compiled_sql_hash: str


class GlossaryAudiences(BaseModel):
    stakeholder: str
    analyst: str
    developer: str


class GlossaryTerm(BaseModel):
    id: str
    label: str
    synonyms: list[str] = Field(default_factory=list)
    owner: str
    audiences: GlossaryAudiences


class QueryResult(BaseModel):
    request_id: str
    trace_id: str
    status: Literal["completed"] = "completed"
    state_classification: Literal["data_present", "syncing_stale", "true_zero_empty"]
    data: QueryData
    ux_warnings: list[UXWarning] = Field(default_factory=list)
    provenance: Provenance
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class QueryJob(BaseModel):
    job_id: str
    request_id: str
    status: Literal["queued", "running", "completed", "cancelled", "failed"]
    result: QueryResult | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None
