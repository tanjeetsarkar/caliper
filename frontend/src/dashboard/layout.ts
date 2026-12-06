import type { DashboardDefinition, DashboardItem } from "../api/dashboards";

export const GRID_COLUMNS = 12;
export const MAX_HEIGHT = 40;

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

export function moveItem(items: DashboardItem[], id: string, dx: number, dy: number): DashboardItem[] {
  return items.map((item) =>
    item.id === id
      ? { ...item, x: clamp(item.x + dx, 0, GRID_COLUMNS - item.w), y: Math.max(0, item.y + dy) }
      : item,
  );
}

export function resizeItem(items: DashboardItem[], id: string, dw: number, dh: number): DashboardItem[] {
  return items.map((item) =>
    item.id === id
      ? { ...item, w: clamp(item.w + dw, 1, GRID_COLUMNS - item.x), h: clamp(item.h + dh, 1, MAX_HEIGHT) }
      : item,
  );
}

export function describePosition(item: DashboardItem): string {
  return `column ${item.x + 1}, row ${item.y + 1}, ${item.w} columns wide, ${item.h} rows tall`;
}

/** Keyboard handler result: new items + announcement, or null if the key isn't handled. */
export function keyboardLayoutChange(
  items: DashboardItem[],
  id: string,
  key: string,
  shift: boolean,
): { items: DashboardItem[]; message: string } | null {
  const delta: Record<string, [number, number]> = {
    ArrowLeft: [-1, 0],
    ArrowRight: [1, 0],
    ArrowUp: [0, -1],
    ArrowDown: [0, 1],
  };
  const step = delta[key];
  if (!step) return null;
  const next = shift ? resizeItem(items, id, step[0], step[1]) : moveItem(items, id, step[0], step[1]);
  const item = next.find((entry) => entry.id === id);
  if (!item) return null;
  return { items: next, message: `${shift ? "Resized" : "Moved"} to ${describePosition(item)}.` };
}

/** Drops filter targets that point at removed items, so the definition stays valid. */
export function pruneFilterTargets(definition: DashboardDefinition): DashboardDefinition {
  const ids = new Set(definition.tabs.flatMap((tab) => tab.items.map((item) => item.id)));
  return {
    ...definition,
    filters: definition.filters.map((filter) => {
      if (!filter.applies_to) return filter;
      return { ...filter, applies_to: filter.applies_to.filter((id) => ids.has(id)) };
    }),
  };
}
