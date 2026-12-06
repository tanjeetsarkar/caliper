# Build dashboards

A dashboard is a page of charts, text and headers on a 12-column grid, with filters at
the top. Analysts, stewards and admins can build them; everyone can view published ones.

## Make a chart

1. Open **Explore**.
2. Choose a **Data set**, one or more **Metrics** and, optionally, fields to
   **Break down by** (for example *Order date* by month, or *Region*).
3. Choose a **Chart type**: Big number, Line, Area, Bar, Pie, Table, Pivot table, Cohort
   matrix, Heatmap or Scatter. Types that don't fit your selection are disabled, with
   the reason shown.
4. **Save chart** gives it a name; **Add to dashboard** saves it and places it on a
   dashboard in one step.

Saved charts are listed under **Charts** and can be reused on many dashboards. Editing a
chart updates it everywhere it is used.

## Lay out a dashboard

1. **Dashboards** → **New dashboard**, or open one and press **Edit**.
2. **Add item** → **Add chart**, **Add text** (Markdown), **Add header** or **Add tab**.
3. Drag items by their handle and resize from the corner. With the keyboard, focus an
   item and use the **arrow keys** to move it, **Shift + arrow keys** to resize.
4. Press **Done**. Changes are saved for you.

Use **Settings** while editing to set:

- **Theme**: Default, Colour-blind safe, High contrast or Dark.
- **Cross-filter**: when on, clicking a bar, slice or point filters the other charts.
  Click it again, or use **Clear all filters**, to undo.

## Add filters

While editing, **Add filter**:

| Kind | Example | Default |
| --- | --- | --- |
| Time range | *Order date* | A preset such as last 12 months, or fixed dates |
| Field values | *Region* | Optional preselected values |

Under **Applies to**, choose the charts the filter affects (all by default). A chart
ignores filters on fields its data set does not have.

The current filter values are kept in the page address, so **Copy share link** shares
exactly what you see.

## Publish and share

- New dashboards are **drafts**, visible only to editors. Use **⋯** → **Publish** to make
  a dashboard visible to everyone in your organization.
- **⋯** → **Duplicate** copies it, for example to try a different layout.
- People only ever see the rows they are allowed to see, so sharing a dashboard never
  shares someone else's data.

## Move dashboards between environments

**⋯** → **Export YAML** downloads the dashboard *and* its charts as one file.
**Dashboards** → **Import YAML** creates a copy in another Caliper (for example from
staging to production). You can keep these files in Git alongside your metrics.

```yaml
format: caliper/dashboard@1
title: Sales overview
description: Weekly sales review
definition:
  version: 2
  theme: default            # default | colorblind | high_contrast | dark
  cross_filter: true
  filters:
    - id: period
      label: Period
      kind: time_range       # time_range | dimension
      dimension: order_date
      default: { preset: last_12_months }
    - id: region
      label: Region
      kind: dimension
      dimension: region
      applies_to: [revenue_trend]   # item ids; omit for all charts
  tabs:
    - id: main
      title: Overview
      items:
        - { id: intro, type: text, markdown: "**Revenue** is gross order value.", x: 0, y: 0, w: 12, h: 2 }
        - { id: revenue_trend, type: chart, chart_id: c1, x: 0, y: 2, w: 8, h: 8 }
charts:
  - ref: c1                  # matched to chart_id above; new ids are assigned on import
    title: Revenue by month
    viz_type: line           # kpi | line | bar | area | pie | table | pivot | cohort | heatmap | scatter
    query:
      model: orders
      metrics: [revenue]
      dimensions: [{ name: order_date, granularity: month }]
```

Import checks that every metric and field exists in the live metric version, and gives
a plain error if not.
