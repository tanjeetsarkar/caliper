import type { components } from "../../api/generated";

type Provenance = components["schemas"]["Provenance"];
type Warning = components["schemas"]["UXWarning"];

interface ProvenancePopoverProps {
  provenance: Provenance;
  warnings: Warning[];
  onGlossarySelect?: (term: string) => void;
}

export function ProvenancePopover({ provenance, warnings, onGlossarySelect }: ProvenancePopoverProps) {
  return (
    <details className="provenance">
      <summary aria-label="Explain this number">?</summary>
      <div className="provenance-panel">
        <h3>Explain this number</h3>
        <p><span className={`certification ${provenance.certification_tier}`}>{certificationLabel(provenance.certification_tier)}</span></p>
        {(provenance.metric_definitions ?? []).map((metric) => (
          <div className="definition" key={metric.name}>
            <strong>{metric.label}</strong>
            <p>{metric.stakeholder_summary}</p>
            {metric.analyst_guidance && <p className="muted">{metric.analyst_guidance}</p>}
            {metric.formula_human && <code>{metric.formula_human}</code>}
            {onGlossarySelect && (metric.glossary_refs ?? []).map((term) => (
              <button
                type="button"
                className="glossary-chip"
                key={term}
                onClick={() => onGlossarySelect(term)}
              >
                {term.replaceAll("_", " ")}
              </button>
            ))}
          </div>
        ))}
        <dl>
          <dt>Owner</dt><dd>{provenance.model_owner}</dd>
          <dt>Semantic version</dt><dd>{provenance.semantic_version}</dd>
          <dt>Freshness</dt><dd>{new Date(provenance.data_freshness_at).toLocaleString()}</dd>
          <dt>As of</dt><dd>{provenance.as_of_date_applied ?? "Latest available"}</dd>
          <dt>Security</dt><dd>{provenance.applied_security_policies?.join(", ") || "Tenant-scoped"}</dd>
          <dt>Masked fields</dt><dd>{provenance.masked_columns_active?.join(", ") || "None"}</dd>
          <dt>Served via</dt><dd>{provenance.served_via_rollup ? "Additive rollup" : "Source model"}</dd>
        </dl>
        {warnings.length > 0 && (
          <div className="warning-list">
            <strong>Data cautions</strong>
            {warnings.map((warning) => <p key={`${warning.code}-${warning.message}`}>{warning.message}</p>)}
          </div>
        )}
      </div>
    </details>
  );
}

export function certificationLabel(tier: string): string {
  if (tier === "regulated") return "Audited";
  if (tier === "operational") return "Certified";
  if (tier === "sandbox") return "Sandbox";
  return tier;
}
