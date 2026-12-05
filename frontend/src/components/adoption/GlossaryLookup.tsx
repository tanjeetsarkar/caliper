import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { fetchCatalog, type GlossaryTerm } from "../../api/client";

export function GlossaryLookup({ request }: { request?: { term: string } | null }) {
  const [search, setSearch] = useState("");
  const details = useRef<HTMLDetailsElement>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!request) return;
    setSearch(request.term);
    if (details.current) details.current.open = true;
    input.current?.focus();
  }, [request]);
  const { data, isFetching, error } = useQuery({
    queryKey: ["catalog", search],
    queryFn: ({ signal }) => fetchCatalog(search, signal),
    staleTime: 60_000,
  });

  return (
    <details ref={details} className="glossary-lookup">
      <summary>Glossary</summary>
      <div className="glossary-panel">
        <label>
          Search terms
          <input
            ref={input}
            type="search"
            value={search}
            onChange={(event) => setSearch(event.currentTarget.value)}
            placeholder="Search business terms"
          />
        </label>
        {isFetching && <p className="muted">Searching…</p>}
        {error && <p className="error-text">Glossary is temporarily unavailable.</p>}
        {data?.glossary.length === 0 && <p>No matching glossary terms.</p>}
        <div className="glossary-results">
          {data?.glossary.map((term) => <TermCard key={term.id} term={term} />)}
        </div>
      </div>
    </details>
  );
}

function TermCard({ term }: { term: GlossaryTerm }) {
  return (
    <article className="glossary-term">
      <h3>{term.label}</h3>
      {term.synonyms.length > 0 && <p className="muted">{term.synonyms.join(" · ")}</p>}
      <dl>
        <dt>For stakeholders</dt><dd>{term.audiences.stakeholder}</dd>
        <dt>For analysts</dt><dd>{term.audiences.analyst}</dd>
        <dt>For developers</dt><dd>{term.audiences.developer}</dd>
        <dt>Owner</dt><dd>{term.owner}</dd>
      </dl>
    </article>
  );
}
