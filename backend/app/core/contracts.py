from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SecurityContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    subject: str
    tenant_id: str = Field(min_length=1)
    roles: frozenset[str] = frozenset()
    allowed_org_units: frozenset[str] = frozenset()
    scopes: frozenset[str] = frozenset()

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


class QueryIntent(BaseModel):
    client_request_id: str | None = None
    source_surface: str = "api"
    model: str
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


class Provenance(BaseModel):
    certification_tier: str
    semantic_version: str
    model_owner: str
    as_of_date_applied: date | None = None
    masked_columns_active: list[str] = Field(default_factory=list)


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
    status: Literal["completed"] = "completed"
    data: dict[str, Any]
    ux_warnings: list[UXWarning] = Field(default_factory=list)
    provenance: Provenance
    compiled_sql: str
    parameters: dict[str, Any]
    execution_ms: float = 0.0
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
