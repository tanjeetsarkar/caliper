import * as Tabs from "@radix-ui/react-tabs";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { metricSummary, type CatalogMetric, type GlossaryTerm } from "../api/query";
import { useAuth } from "../auth/AuthContext";
import { useCatalog } from "../hooks/useCatalog";
import { usePageTitle } from "../hooks/usePageTitle";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";
import { humanize } from "../viz/data";
import { certificationLabel } from "../viz/ExplainDrawer";

export function MetricsPage() {
  usePageTitle("Metrics");
  const auth = useAuth();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "glossary" ? "glossary" : "metrics";
  const term = params.get("term");
  const [search, setSearch] = useState("");
  const catalog = useCatalog();
  const needle = search.trim().toLowerCase();
  const matches = (text: string) => text.toLowerCase().includes(needle);
  const models = (catalog.data?.models ?? [])
    .map((model) => ({
      ...model,
      metrics: model.metrics.filter((metric) => matches(`${metric.name} ${metric.label} ${metricSummary(metric)} ${model.label}`)),
    }))
    .filter((model) => model.metrics.length > 0 || matches(model.label));
  const glossary = (catalog.data?.glossary ?? []).filter((item) => matches(`${item.label} ${item.synonyms.join(" ")} ${item.audiences.stakeholder}`));

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Metrics</h1>
          <p className="lead">
            Every number in Caliper comes from these shared definitions, so a metric means the same thing on every dashboard and download.
            {catalog.data && <> Metric version <code>{catalog.data.semantic_version}</code>.</>}
          </p>
        </div>
      </header>
      <div className="toolbar">
        <label htmlFor="metric-search" className="visually-hidden">Search metrics and glossary</label>
        <input id="metric-search" type="search" placeholder="Search metrics and terms" value={search} onChange={(event) => setSearch(event.currentTarget.value)} />
      </div>
      {catalog.error && <ErrorNotice error={catalog.error} action="see the metric catalog" onRetry={() => void catalog.refetch()} />}
      {catalog.isPending && <p role="status">Loading metrics…</p>}
      {catalog.data && (
        <Tabs.Root value={tab} onValueChange={(value) => setParams(value === "glossary" ? { tab: "glossary" } : {}, { replace: true })}>
          <Tabs.List className="tabs-list" aria-label="Catalog sections">
            <Tabs.Trigger className="tab" value="metrics">Metrics</Tabs.Trigger>
            <Tabs.Trigger className="tab" value="glossary">Glossary</Tabs.Trigger>
          </Tabs.List>
          <Tabs.Content value="metrics" className="tab-panel">
            {models.length === 0 && <EmptyState title="No metrics match">Try a different word, or check the Glossary tab.</EmptyState>}
            {models.map((model) => (
              <section className="card catalog-model" key={model.name} aria-labelledby={`model-${model.name}`}>
                <h2 id={`model-${model.name}`}>
                  {model.label} <span className={`badge tier-${model.certification_tier}`}>{certificationLabel(model.certification_tier)}</span>
                </h2>
                <p>{model.description}</p>
                <p className="hint">Owner: {model.owner} · Break down by: {model.dimensions.filter((item) => !item.name.startsWith("__")).map((item) => humanize(item.name)).join(", ")}</p>
                <ul className="metric-list">
                  {model.metrics.map((metric) => (
                    <MetricRow key={metric.name} metric={metric} modelName={model.name} canExplore={auth.can("analyst")} />
                  ))}
                </ul>
              </section>
            ))}
          </Tabs.Content>
          <Tabs.Content value="glossary" className="tab-panel">
            {glossary.length === 0 && <EmptyState title="No terms match">The glossary explains business words used in metric descriptions.</EmptyState>}
            <dl className="glossary">
              {glossary.map((item) => <GlossaryEntry key={item.id} term={item} highlighted={item.id === term} />)}
            </dl>
          </Tabs.Content>
        </Tabs.Root>
      )}
    </div>
  );
}

function MetricRow({ metric, modelName, canExplore }: { metric: CatalogMetric; modelName: string; canExplore: boolean }) {
  const analyst = metric.terminology.analyst;
  return (
    <li>
      <h3>{metric.label} <code className="hint">{metric.name}</code></h3>
      <p>{metricSummary(metric) || "No description yet."}</p>
      {typeof analyst === "string" && analyst !== metricSummary(metric) && <p className="hint">For analysts: {analyst}</p>}
      {metric.direction && <p className="hint">{metric.direction === "higher_is_better" ? "Higher is better." : "Lower is better."}</p>}
      {canExplore && <Link className="button small" to={`/explore?model=${encodeURIComponent(modelName)}&metric=${encodeURIComponent(metric.name)}`}>Explore {metric.label}</Link>}
    </li>
  );
}

function GlossaryEntry({ term, highlighted }: { term: GlossaryTerm; highlighted: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (highlighted) ref.current?.scrollIntoView?.({ block: "center" });
  }, [highlighted]);
  return (
    <div ref={ref} id={`term-${term.id}`} className={highlighted ? "glossary-entry highlighted" : "glossary-entry"}>
      <dt>{term.label}{term.synonyms.length > 0 && <span className="hint"> (also: {term.synonyms.join(", ")})</span>}</dt>
      <dd>
        <p>{term.audiences.stakeholder}</p>
        {term.audiences.analyst && term.audiences.analyst !== term.audiences.stakeholder && <p className="hint">For analysts: {term.audiences.analyst}</p>}
        <p className="hint">Owner: {term.owner}</p>
      </dd>
    </div>
  );
}
