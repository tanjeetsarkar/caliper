import type { VizType } from "../api/charts";
import type { CatalogModel } from "../api/query";
import { areaPlugin, barPlugin, linePlugin } from "./plugins/cartesian";
import { cohortPlugin } from "./plugins/cohort";
import { heatmapPlugin } from "./plugins/heatmap";
import { kpiPlugin } from "./plugins/kpi";
import { piePlugin } from "./plugins/pie";
import { scatterPlugin } from "./plugins/scatter";
import { pivotPlugin, tablePlugin } from "./plugins/table";
import type { VizPlugin } from "./types";

const plugins = new Map<VizType, VizPlugin>();

export function registerViz(plugin: VizPlugin): void {
  plugins.set(plugin.type, plugin);
}

[kpiPlugin, linePlugin, barPlugin, areaPlugin, piePlugin, tablePlugin, pivotPlugin, cohortPlugin, heatmapPlugin, scatterPlugin]
  .forEach(registerViz);

export function getViz(type: VizType): VizPlugin {
  return plugins.get(type) ?? tablePlugin;
}

export function allViz(): VizPlugin[] {
  return [...plugins.values()];
}

/** Returns null when the selection fits the plugin, otherwise the plain-language hint. */
export function selectionProblem(
  plugin: VizPlugin,
  metrics: string[],
  dimensions: string[],
  model?: CatalogModel,
): string | null {
  const { controls } = plugin;
  if (metrics.length < controls.metrics.min || metrics.length > controls.metrics.max) return controls.hint;
  if (dimensions.length < controls.dimensions.min || dimensions.length > controls.dimensions.max) return controls.hint;
  if (controls.timeDimension) {
    const first = model?.dimensions.find((dimension) => dimension.name === dimensions[0]);
    if (first?.type !== "time") return controls.hint;
  }
  return null;
}
