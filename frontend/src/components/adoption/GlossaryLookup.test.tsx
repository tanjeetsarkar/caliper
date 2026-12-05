import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { fetchCatalog } from "../../api/client";
import { queryResult } from "../../test/fixtures";
import { ProvenancePopover } from "../tiles/ProvenancePopover";
import { GlossaryLookup } from "./GlossaryLookup";

vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  fetchCatalog: vi.fn(),
}));

afterEach(cleanup);

it("opens the referenced glossary term from provenance for all three audiences", async () => {
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "test",
    models: [],
    glossary: [{
      id: "cohort_age",
      label: "Cohort age",
      synonyms: [],
      owner: "Analytics",
      audiences: { stakeholder: "Business meaning", analyst: "Analysis guidance", developer: "SQL details" },
    }],
  });
  const result = queryResult();
  result.provenance.metric_definitions = [{
    name: "revenue",
    label: "Revenue",
    stakeholder_summary: "Meaning",
    analyst_guidance: null,
    formula_human: "SUM(value)",
    glossary_refs: ["cohort_age"],
  }];
  function Example() {
    const [request, setRequest] = useState<{ term: string } | null>(null);
    return (
      <>
        <GlossaryLookup request={request} />
        <ProvenancePopover
          provenance={result.provenance}
          warnings={[]}
          onGlossarySelect={(term) => setRequest({ term })}
        />
      </>
    );
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><Example /></QueryClientProvider>);
  fireEvent.click(screen.getByLabelText("Explain this number"));
  fireEvent.click(screen.getByRole("button", { name: /cohort age/i }));
  await waitFor(() => expect(screen.getByLabelText("Search terms")).toHaveProperty("value", "cohort_age"));
  expect(await screen.findByText("Business meaning")).toBeTruthy();
  expect(screen.getByText("Analysis guidance")).toBeTruthy();
  expect(screen.getByText("SQL details")).toBeTruthy();
});
