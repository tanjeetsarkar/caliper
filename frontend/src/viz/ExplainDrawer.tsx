import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import type { Provenance, UXWarning } from "../api/query";
import { Drawer } from "../ui/Dialog";

export function certificationLabel(tier: string): string {
  if (tier === "regulated") return "Audited";
  if (tier === "operational") return "Certified";
  if (tier === "sandbox") return "Sandbox";
  return tier;
}

export function ExplainDrawer({ open, onOpenChange, title, provenance, warnings, children }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  provenance: Provenance;
  warnings: UXWarning[];
  children?: ReactNode;
}) {
  return (
    <Drawer open={open} onOpenChange={onOpenChange} title="Explain this number" description={title}>
      <p>
        <span className={`badge tier-${provenance.certification_tier}`}>{certificationLabel(provenance.certification_tier)}</span>
      </p>
      {(provenance.metric_definitions ?? []).map((metric) => (
        <section className="definition" key={metric.name} aria-label={metric.label}>
          <h3>{metric.label}</h3>
          <p>{metric.stakeholder_summary}</p>
          {metric.analyst_guidance && <p className="hint">{metric.analyst_guidance}</p>}
          {metric.formula_human && <p><code>{metric.formula_human}</code></p>}
          {(metric.glossary_refs ?? []).length > 0 && (
            <p>
              Glossary:{" "}
              {(metric.glossary_refs ?? []).map((term) => (
                <Link key={term} className="chip" to={`/metrics?tab=glossary&term=${encodeURIComponent(term)}`}>
                  {term.replaceAll("_", " ")}
                </Link>
              ))}
            </p>
          )}
        </section>
      ))}
      <dl className="facts">
        <dt>Owner</dt><dd>{provenance.model_owner}</dd>
        <dt>Metric version</dt><dd><code>{provenance.semantic_version.slice(0, 12)}</code></dd>
        <dt>Data as of</dt>
        <dd>
          {new Date(provenance.data_freshness_at).toLocaleString()}
          {provenance.freshness_status === "stale" ? " (behind the freshness target)" : ""}
        </dd>
        <dt>Point in time</dt><dd>{provenance.as_of_date_applied ?? "Latest available"}</dd>
        <dt>Access rules</dt><dd>{provenance.applied_security_policies?.join(", ") || "Your organisation only"}</dd>
        <dt>Hidden fields</dt><dd>{provenance.masked_columns_active?.join(", ") || "None"}</dd>
        <dt>Served from</dt><dd>{provenance.served_via_rollup ? "Pre-aggregated summary" : "Source data"}</dd>
      </dl>
      {warnings.length > 0 && (
        <div className="notice warning">
          <strong>Things to keep in mind</strong>
          {warnings.map((warning) => <p key={`${warning.code}-${warning.message}`}>{warning.message}</p>)}
        </div>
      )}
      {children}
    </Drawer>
  );
}
