import { useState } from "react";

import type {
  DashboardDefinition,
  DashboardFilter,
  DashboardItem,
  DashboardTheme,
} from "../api/dashboards";
import { newItemId } from "../api/dashboards";
import type { CatalogModel } from "../api/query";
import { Dialog } from "../ui/Dialog";
import { humanize } from "../viz/data";
import { THEMES } from "../viz/themes";
import { TIME_PRESETS } from "./filters";

export interface DashboardSettings {
  title: string;
  description: string;
  definition: DashboardDefinition;
}

interface DashboardSettingsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  value: DashboardSettings;
  models: CatalogModel[];
  itemLabel: (item: DashboardItem) => string;
  onApply: (value: DashboardSettings) => void;
}

export function DashboardSettingsDialog(props: DashboardSettingsDialogProps) {
  return props.open ? <SettingsForm {...props} /> : null;
}

function SettingsForm({ open, onOpenChange, value, models, itemLabel, onApply }: DashboardSettingsDialogProps) {
  const [title, setTitle] = useState(value.title);
  const [description, setDescription] = useState(value.description);
  const [theme, setTheme] = useState<DashboardTheme>(value.definition.theme);
  const [crossFilter, setCrossFilter] = useState(value.definition.cross_filter);
  const [filters, setFilters] = useState<DashboardFilter[]>(value.definition.filters);
  const [error, setError] = useState<string | null>(null);
  const dimensions = [...new Map(models.flatMap((model) => model.dimensions).map((item) => [item.name, item])).values()];
  const chartItems = value.definition.tabs.flatMap((tab) => tab.items).filter((item) => item.type === "chart");
  const update = (id: string, patch: Partial<DashboardFilter>) =>
    setFilters(filters.map((filter) => (filter.id === id ? { ...filter, ...patch } : filter)));

  const apply = () => {
    if (!title.trim()) return setError("Give the dashboard a title.");
    if (filters.some((filter) => !filter.label.trim() || !filter.dimension)) {
      return setError("Every filter needs a label and a field.");
    }
    onApply({
      title: title.trim(),
      description,
      definition: { ...value.definition, theme, cross_filter: crossFilter, filters },
    });
    onOpenChange(false);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Dashboard settings"
      className="wide"
      footer={
        <>
          <button type="button" className="button" onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="button" className="button primary" onClick={apply}>Apply</button>
        </>
      }
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor="settings-title">Title</label>
          <input id="settings-title" value={title} onChange={(event) => setTitle(event.currentTarget.value)} aria-invalid={!title.trim() || undefined} />
        </div>
        <div className="field">
          <label htmlFor="settings-description">Description</label>
          <textarea id="settings-description" rows={2} value={description} onChange={(event) => setDescription(event.currentTarget.value)} />
        </div>
        <div className="field">
          <label htmlFor="settings-theme">Colour theme</label>
          <select id="settings-theme" value={theme} onChange={(event) => setTheme(event.currentTarget.value as DashboardTheme)} aria-describedby="settings-theme-hint">
            {(Object.keys(THEMES) as DashboardTheme[]).map((key) => <option key={key} value={key}>{THEMES[key].label}</option>)}
          </select>
          <p className="hint" id="settings-theme-hint">{THEMES[theme].description}</p>
        </div>
        <label className="check">
          <input type="checkbox" checked={crossFilter} onChange={(event) => setCrossFilter(event.currentTarget.checked)} />
          Clicking a data point filters the other charts (cross-filter)
        </label>
      </div>
      <fieldset className="filters-editor">
        <legend>Filters</legend>
        {filters.length === 0 && <p className="hint">No filters yet. Filters appear above the charts for everyone viewing the dashboard.</p>}
        {filters.map((filter, index) => (
          <div className="filter-row" key={filter.id} role="group" aria-label={`Filter ${index + 1}`}>
            <div className="field">
              <label htmlFor={`fl-${filter.id}`}>Label</label>
              <input id={`fl-${filter.id}`} value={filter.label} onChange={(event) => update(filter.id, { label: event.currentTarget.value })} />
            </div>
            <div className="field">
              <label htmlFor={`fk-${filter.id}`}>Type</label>
              <select
                id={`fk-${filter.id}`}
                value={filter.kind}
                onChange={(event) => update(filter.id, { kind: event.currentTarget.value as DashboardFilter["kind"], default: null, dimension: "" })}
              >
                <option value="time_range">Date range</option>
                <option value="dimension">List of values</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor={`fd-${filter.id}`}>Field</label>
              <select id={`fd-${filter.id}`} value={filter.dimension} onChange={(event) => update(filter.id, { dimension: event.currentTarget.value })}>
                <option value="">Choose a field</option>
                {dimensions
                  .filter((item) => (filter.kind === "time_range" ? item.type === "time" : item.type !== "time"))
                  .map((item) => <option key={item.name} value={item.name}>{humanize(item.name)}</option>)}
              </select>
            </div>
            {filter.kind === "time_range" && (
              <div className="field">
                <label htmlFor={`fv-${filter.id}`}>Default</label>
                <select
                  id={`fv-${filter.id}`}
                  value={(filter.default as { preset?: string } | null)?.preset ?? ""}
                  onChange={(event) => update(filter.id, { default: event.currentTarget.value ? { preset: event.currentTarget.value } : null })}
                >
                  <option value="">All time</option>
                  {TIME_PRESETS.map((preset) => <option key={preset.value} value={preset.value}>{preset.label}</option>)}
                </select>
              </div>
            )}
            <div className="field">
              <label htmlFor={`fa-${filter.id}`}>Applies to</label>
              <select
                id={`fa-${filter.id}`}
                value={filter.applies_to ? "some" : "all"}
                onChange={(event) => update(filter.id, { applies_to: event.currentTarget.value === "all" ? null : chartItems.map((item) => item.id) })}
              >
                <option value="all">Every chart with this field</option>
                <option value="some">Only the charts I pick</option>
              </select>
            </div>
            {filter.applies_to && (
              <fieldset className="applies-to">
                <legend className="visually-hidden">Charts this filter applies to</legend>
                {chartItems.map((item) => (
                  <label className="check" key={item.id}>
                    <input
                      type="checkbox"
                      checked={filter.applies_to?.includes(item.id) ?? false}
                      onChange={(event) => update(filter.id, {
                        applies_to: event.currentTarget.checked
                          ? [...(filter.applies_to ?? []), item.id]
                          : (filter.applies_to ?? []).filter((id) => id !== item.id),
                      })}
                    />
                    {itemLabel(item)}
                  </label>
                ))}
              </fieldset>
            )}
            <button type="button" className="button small danger-text" onClick={() => setFilters(filters.filter((item) => item.id !== filter.id))}>
              Remove filter
            </button>
          </div>
        ))}
        <button
          type="button"
          className="button"
          onClick={() => setFilters([...filters, { id: newItemId("filter"), label: "", kind: "dimension", dimension: "", default: null, applies_to: null }])}
        >
          Add filter
        </button>
      </fieldset>
      {error && <p className="field-error" role="alert">{error}</p>}
    </Dialog>
  );
}
