import { useMemo, useState } from "react";

import type { DashboardDefinition, DashboardFilter } from "../api/dashboards";
import type { CatalogModel, QueryIntent } from "../api/query";
import { useQueryIntent } from "../hooks/useQueryIntent";
import { Popover } from "../ui/Popover";
import { categoryLabel, humanize } from "../viz/data";
import { describeValue, TIME_PRESETS, type DashboardViewState, type FilterValue } from "./filters";

interface FilterBarProps {
  definition: DashboardDefinition;
  state: DashboardViewState;
  models: CatalogModel[];
  itemTitle: (itemId: string) => string;
  onChange: (state: DashboardViewState) => void;
}

export function FilterBar({ definition, state, models, itemTitle, onChange }: FilterBarProps) {
  const setValue = (id: string, value: FilterValue | null) =>
    onChange({ ...state, values: { ...state.values, [id]: value } });
  const active = Object.values(state.values).some(Boolean) || state.cross.length > 0;
  if (definition.filters.length === 0 && state.cross.length === 0) return null;
  return (
    <section className="filter-bar" aria-label="Dashboard filters">
      {definition.filters.map((filter) =>
        filter.kind === "time_range" ? (
          <TimeFilter key={filter.id} filter={filter} value={state.values[filter.id] ?? null} onChange={(value) => setValue(filter.id, value)} />
        ) : (
          <DimensionFilter
            key={filter.id}
            filter={filter}
            value={state.values[filter.id] ?? null}
            models={models}
            onChange={(value) => setValue(filter.id, value)}
          />
        ),
      )}
      {state.cross.map((cross) => (
        <span className="chip active" key={`${cross.dimension}-${cross.value}`}>
          {humanize(cross.dimension)} is {categoryLabel(cross.value)}
          <span className="hint"> (from {itemTitle(cross.sourceItemId)})</span>
          <button
            type="button"
            className="chip-remove"
            aria-label={`Remove filter ${humanize(cross.dimension)} is ${cross.value}`}
            onClick={() => onChange({ ...state, cross: state.cross.filter((item) => item !== cross) })}
          >
            ×
          </button>
        </span>
      ))}
      {active && (
        <button
          type="button"
          className="button link"
          onClick={() => onChange({
            ...state,
            cross: [],
            values: Object.fromEntries(definition.filters.map((filter) => [filter.id, null])),
          })}
        >
          Clear all filters
        </button>
      )}
    </section>
  );
}

function TimeFilter({ filter, value, onChange }: {
  filter: DashboardFilter;
  value: FilterValue | null;
  onChange: (value: FilterValue | null) => void;
}) {
  const time = value?.kind === "time_range" ? value : null;
  const [custom, setCustom] = useState(Boolean(time && !time.preset));
  const [start, setStart] = useState(time?.start_date ?? "");
  const [end, setEnd] = useState(time?.end_date ?? "");
  const selectValue = custom ? "custom" : time?.preset ?? "";
  return (
    <div className="filter">
      <label htmlFor={`filter-${filter.id}`}>{filter.label}</label>
      <select
        id={`filter-${filter.id}`}
        value={selectValue}
        onChange={(event) => {
          const next = event.currentTarget.value;
          setCustom(next === "custom");
          if (next === "custom") return;
          onChange(next ? { kind: "time_range", preset: next } : null);
        }}
      >
        <option value="">All time</option>
        {TIME_PRESETS.map((preset) => <option key={preset.value} value={preset.value}>{preset.label}</option>)}
        <option value="custom">Custom range…</option>
      </select>
      {custom && (
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            if (start && end && end > start) onChange({ kind: "time_range", start_date: start, end_date: end });
          }}
        >
          <label className="visually-hidden" htmlFor={`filter-${filter.id}-start`}>Start date</label>
          <input id={`filter-${filter.id}-start`} type="date" value={start} onChange={(event) => setStart(event.currentTarget.value)} />
          <label className="visually-hidden" htmlFor={`filter-${filter.id}-end`}>End date</label>
          <input id={`filter-${filter.id}-end`} type="date" value={end} onChange={(event) => setEnd(event.currentTarget.value)} />
          <button type="submit" className="button small" disabled={!start || !end || end <= start}>Apply</button>
        </form>
      )}
    </div>
  );
}

function DimensionFilter({ filter, value, models, onChange }: {
  filter: DashboardFilter;
  value: FilterValue | null;
  models: CatalogModel[];
  onChange: (value: FilterValue | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const selected = value?.kind === "dimension" ? value.values : [];
  return (
    <div className="filter">
      <span className="filter-label" id={`filter-${filter.id}-label`}>{filter.label}</span>
      <Popover
        label={`${filter.label}: ${describeValue(value)}. Change filter`}
        open={open}
        onOpenChange={setOpen}
        trigger={<>{describeValue(value)} <span aria-hidden="true">▾</span></>}
      >
        {open && (
          <DimensionValues
            filter={filter}
            models={models}
            selected={selected}
            onChange={(values) => onChange(values.length ? { kind: "dimension", values } : null)}
          />
        )}
      </Popover>
    </div>
  );
}

function DimensionValues({ filter, models, selected, onChange }: {
  filter: DashboardFilter;
  models: CatalogModel[];
  selected: string[];
  onChange: (values: string[]) => void;
}) {
  const intent = useMemo<QueryIntent | null>(() => {
    const model = models.find((item) => item.dimensions.some((dimension) => dimension.name === filter.dimension));
    if (!model || model.metrics.length === 0) return null;
    return {
      client_request_id: null,
      source_surface: "dashboard_filter",
      model: model.name,
      metrics: [model.metrics[0].name],
      dimensions: [{ name: filter.dimension, granularity: null }],
      time_range: null,
      filters: [],
      order_by: [{ field: filter.dimension, direction: "asc" }],
      as_of_date: null,
      limit: 200,
    };
  }, [filter.dimension, models]);
  const result = useQueryIntent(intent);
  const options = (result.data?.data.columns[filter.dimension] ?? [])
    .filter((item) => item !== null)
    .map(String);
  const toggle = (option: string) =>
    onChange(selected.includes(option) ? selected.filter((item) => item !== option) : [...selected, option]);
  return (
    <fieldset className="value-list">
      <legend>{filter.label}</legend>
      {result.isPending && intent && <p className="hint">Loading values…</p>}
      {!intent && <p className="hint">No metric uses this field.</p>}
      {result.error && <p className="hint">Couldn't load values.</p>}
      {options.map((option) => (
        <label key={option} className="check">
          <input type="checkbox" checked={selected.includes(option)} onChange={() => toggle(option)} />
          {categoryLabel(option)}
        </label>
      ))}
      {selected.length > 0 && <button type="button" className="button link" onClick={() => onChange([])}>Clear</button>}
    </fieldset>
  );
}
