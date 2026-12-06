# Caliper UX guidelines

These rules keep the Caliper interface predictable for every role. They apply to all new screens in `frontend/`. Shared primitives live in `frontend/src/ui/` and are built on Radix UI; colours and spacing come from `frontend/src/styles/tokens.css`.

## Interaction contract

| Pattern | Use it for | Example |
| --- | --- | --- |
| **Dialog** | A short, focused task or a confirmation | Save chart, New metric draft, "Make this version live?" |
| **Drawer** (side panel) | Details next to the work, without leaving the page | Explain this number, See changes, Add item |
| **Popover** | Small context for one element | Filter value picker, help text |
| **Toast** | The outcome of an async action | "Dashboard saved", "Link copied" |

Every overlay follows the same rules:

- **Esc** closes it.
- Focus moves into it, stays trapped inside while it is open, and returns to the control that opened it.
- The close button is at the **top right**, labelled "Close".
- The primary action is at the **bottom right**, and the secondary action (Cancel) sits to its left.
- Destructive actions (Delete, Make live, Roll back) always ask for confirmation in a Dialog that names the thing affected. The confirm button repeats the verb, for example "Delete" or "Roll back", not "OK".
- Dashboards have an explicit **Edit** mode. Changes are only stored after **Save**, and **Cancel** discards them.

## Errors

Use `humanError()` from `src/api/errors.ts`. Never show raw status codes or stack traces.

| Situation | What the user sees |
| --- | --- |
| Network failure | "Can't reach the Caliper server. Check that it is running, then try again." with a **Retry** button |
| 401 | Return to the sign-in page, then come back to the same page afterwards |
| 403 | "You don't have permission to *{action}*. Ask an admin for the *{Role}* role." |
| 409 / 422 | The server's message as written, because it explains the conflict or validation problem |
| Other | "Something went wrong" with the server message (if any) and Retry |

## Empty states

An empty state explains what the page is for in one or two sentences and offers **one** primary action, for example "Dashboards collect saved charts so everyone sees the same numbers" with an "Add chart" button. Viewers get the explanation without the action.

## Click budgets

These budgets are checked by the Playwright specs in `frontend/e2e/`:

| Task | Budget |
| --- | --- |
| Open a dashboard from Home or Dashboards | ≤ 2 clicks |
| Change a dashboard filter | ≤ 2 clicks |
| Explain a number | 1 click |
| Build and preview a chart from a metric | ≤ 3 clicks |
| Add a saved chart to a dashboard | ≤ 2 clicks |
| Make a metric version live (steward) | ≤ 2 clicks from Changes |

Prefer sensible defaults over extra steps. For example, Explore recommends a chart type and the save dialog includes "Add to dashboard".

## Copy rules

- Use plain words and sentence case. Address the user as "you".
- Use these terms in UI copy:

  | Say | Don't say |
  | --- | --- |
  | Changes | governance |
  | metric version | semantic release |
  | Make live | activate |
  | Roll back to this version | revert / rollback deployment |
  | Draft, Published | private / public state |
  | Data set | semantic model (in UI copy) |

- Button labels are verbs: "Save chart", "Copy share link", "Test connection".
- Explain metrics with their plain-language description. Link glossary terms to the Metrics → Glossary tab.
- Dates are shown in the user's locale, and numbers are formatted with grouping separators.

## Accessibility (WCAG 2.2 AA)

- Every page has landmarks (`header`, `nav`, `main`), a "Skip to main content" link, and one `h1`. Headings never skip levels.
- Focus is always visible (`--focus-ring`). Do not remove outlines without a replacement.
- All controls have a visible label or an `aria-label`. Icon-only buttons need an `aria-label`.
- Every chart has an `aria-label` summary and a "View as table" fallback. Colour is never the only signal.
- Dashboard themes (default, colorblind, high contrast, dark) keep a contrast of at least 3:1 against the chart background. This is checked in `src/viz/registry.test.ts`.
- Drag and drop always has a keyboard alternative. In dashboard edit mode, select an item, use the arrow keys to move it and Shift+arrow keys to resize it. Changes are announced through `aria-live`.
- Respect `prefers-reduced-motion`: animations and chart transitions are turned off.
- Component tests run `vitest-axe`, and end-to-end tests run `@axe-core/playwright`. New screens should add an axe check.
