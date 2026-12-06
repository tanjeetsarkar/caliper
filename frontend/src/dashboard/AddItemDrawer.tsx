import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { listCharts } from "../api/charts";
import { Drawer } from "../ui/Dialog";
import { ErrorNotice } from "../ui/ErrorNotice";
import { getViz } from "../viz/registry";

interface AddItemDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAddChart: (chartId: string) => void;
  onAddText?: (markdown: string) => void;
  onAddHeader?: (text: string) => void;
  onAddTab?: (title: string) => void;
  pending?: boolean;
}

export function AddItemDrawer({ open, onOpenChange, onAddChart, onAddText, onAddHeader, onAddTab, pending }: AddItemDrawerProps) {
  const [search, setSearch] = useState("");
  const [text, setText] = useState("");
  const [header, setHeader] = useState("");
  const [tab, setTab] = useState("");
  const charts = useQuery({ queryKey: ["charts"], queryFn: ({ signal }) => listCharts(signal), enabled: open });
  const matches = (charts.data ?? []).filter((chart) =>
    `${chart.title} ${chart.description}`.toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <Drawer open={open} onOpenChange={onOpenChange} title="Add to dashboard" description="Pick a saved chart, or add text and layout.">
      <section aria-labelledby="add-charts-heading">
        <h3 id="add-charts-heading">Saved charts</h3>
        <label className="visually-hidden" htmlFor="add-chart-search">Search saved charts</label>
        <input id="add-chart-search" data-autofocus type="search" placeholder="Search saved charts" value={search} onChange={(event) => setSearch(event.currentTarget.value)} />
        {charts.error && <ErrorNotice error={charts.error} action="see charts" onRetry={() => void charts.refetch()} />}
        {charts.isPending && <p className="hint">Loading charts…</p>}
        {charts.data && matches.length === 0 && (
          <p className="hint">No saved charts{search ? " match your search" : " yet"}. <Link to="/explore">Build a chart</Link></p>
        )}
        <ul className="pick-list">
          {matches.map((chart) => (
            <li key={chart.id}>
              <span aria-hidden="true" className="viz-icon">{getViz(chart.viz_type).icon}</span>
              <span className="pick-text">
                <strong>{chart.title}</strong>
                <span className="hint">{getViz(chart.viz_type).label}{chart.description ? ` · ${chart.description}` : ""}</span>
              </span>
              <button type="button" className="button small" disabled={pending} onClick={() => onAddChart(chart.id)} aria-label={`Add ${chart.title}`}>
                Add
              </button>
            </li>
          ))}
        </ul>
      </section>
      {onAddHeader && (
        <form className="inline-form" onSubmit={(event) => { event.preventDefault(); if (header.trim()) { onAddHeader(header.trim()); setHeader(""); } }}>
          <label htmlFor="add-header">Section header</label>
          <div className="row">
            <input id="add-header" value={header} onChange={(event) => setHeader(event.currentTarget.value)} />
            <button type="submit" className="button small" disabled={!header.trim()}>Add header</button>
          </div>
        </form>
      )}
      {onAddText && (
        <form className="inline-form" onSubmit={(event) => { event.preventDefault(); if (text.trim()) { onAddText(text.trim()); setText(""); } }}>
          <label htmlFor="add-text">Text block</label>
          <textarea id="add-text" rows={3} value={text} onChange={(event) => setText(event.currentTarget.value)} />
          <button type="submit" className="button small" disabled={!text.trim()}>Add text</button>
        </form>
      )}
      {onAddTab && (
        <form className="inline-form" onSubmit={(event) => { event.preventDefault(); if (tab.trim()) { onAddTab(tab.trim()); setTab(""); } }}>
          <label htmlFor="add-tab">New tab</label>
          <div className="row">
            <input id="add-tab" value={tab} onChange={(event) => setTab(event.currentTarget.value)} />
            <button type="submit" className="button small" disabled={!tab.trim()}>Add tab</button>
          </div>
        </form>
      )}
    </Drawer>
  );
}
