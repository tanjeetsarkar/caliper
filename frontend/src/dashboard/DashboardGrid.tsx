import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import ReactGridLayout, { useContainerWidth, verticalCompactor, type Layout } from "react-grid-layout";
import "react-grid-layout/css/styles.css";
import "react-resizable/css/styles.css";

import type { DashboardItem } from "../api/dashboards";
import { describePosition, GRID_COLUMNS, keyboardLayoutChange, MAX_HEIGHT } from "./layout";

export const ROW_HEIGHT = 30;
const MARGIN = 12;

interface DashboardGridProps {
  items: DashboardItem[];
  editing: boolean;
  itemLabel: (item: DashboardItem) => string;
  renderItem: (item: DashboardItem) => ReactNode;
  onItemsChange?: (items: DashboardItem[]) => void;
  onRemove?: (item: DashboardItem) => void;
}

export function DashboardGrid(props: DashboardGridProps) {
  return props.editing ? <EditableGrid {...props} /> : <StaticGrid {...props} />;
}

function StaticGrid({ items, renderItem, itemLabel }: DashboardGridProps) {
  return (
    <div className="dashboard-grid" style={{ "--row-height": `${ROW_HEIGHT}px` } as CSSProperties}>
      {items.map((item) => (
        <div
          key={item.id}
          className={`grid-item ${item.type}`}
          aria-label={item.type === "chart" ? undefined : itemLabel(item)}
          style={{ gridColumn: `${item.x + 1} / span ${item.w}`, gridRow: `${item.y + 1} / span ${item.h}` }}
        >
          {renderItem(item)}
        </div>
      ))}
    </div>
  );
}

function EditableGrid({ items, itemLabel, renderItem, onItemsChange, onRemove }: DashboardGridProps) {
  const { width, containerRef, mounted } = useContainerWidth();
  const [selected, setSelected] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const pending = useRef<{ id: string; verb: string } | null>(null);
  const helpId = useId();

  useEffect(() => {
    if (!pending.current) return;
    const item = items.find((entry) => entry.id === pending.current?.id);
    if (item) setAnnouncement(`${pending.current.verb} ${itemLabel(item)} to ${describePosition(item)}.`);
    pending.current = null;
  }, [items, itemLabel]);

  const layout: Layout = items.map((item) => ({ i: item.id, x: item.x, y: item.y, w: item.w, h: item.h, maxH: MAX_HEIGHT }));
  const applyLayout = (next: Layout) => {
    const byId = new Map(next.map((entry) => [entry.i, entry]));
    const changed = items.map((item) => {
      const entry = byId.get(item.id);
      return entry ? { ...item, x: entry.x, y: entry.y, w: entry.w, h: entry.h } : item;
    });
    if (changed.some((item, index) => JSON.stringify(item) !== JSON.stringify(items[index]))) onItemsChange?.(changed);
  };

  return (
    <div className="grid-editor">
      <p id={helpId} className="hint">
        Drag an item by its handle, or select it and use the arrow keys to move it. Hold Shift with the arrow keys to resize.
      </p>
      <div className="visually-hidden" aria-live="polite" role="status">{announcement}</div>
      <div ref={containerRef}>
        {mounted && (
          <ReactGridLayout
            width={width}
            layout={layout}
            gridConfig={{ cols: GRID_COLUMNS, rowHeight: ROW_HEIGHT, margin: [MARGIN, MARGIN] }}
            dragConfig={{ enabled: true, handle: ".drag-handle" }}
            resizeConfig={{ enabled: true, handles: ["se"] }}
            compactor={verticalCompactor}
            onLayoutChange={applyLayout}
          >
            {items.map((item) => (
              <div key={item.id} className={`grid-item editing${selected === item.id ? " selected" : ""}`}>
                <div className="edit-bar">
                  <span className="drag-handle" aria-hidden="true" title="Drag to move">⠿</span>
                  <button
                    type="button"
                    className="edit-select"
                    aria-pressed={selected === item.id}
                    aria-describedby={helpId}
                    aria-label={`${itemLabel(item)}, ${describePosition(item)}`}
                    onClick={() => setSelected(selected === item.id ? null : item.id)}
                    onKeyDown={(event) => {
                      if (selected !== item.id) return;
                      if (event.key === "Escape") {
                        setSelected(null);
                        return;
                      }
                      const change = keyboardLayoutChange(items, item.id, event.key, event.shiftKey);
                      if (!change) return;
                      event.preventDefault();
                      pending.current = { id: item.id, verb: event.shiftKey ? "Resized" : "Moved" };
                      onItemsChange?.(change.items);
                    }}
                  >
                    {selected === item.id ? "Selected: " : ""}{itemLabel(item)}
                  </button>
                  <button type="button" className="button small" onClick={() => onRemove?.(item)} aria-label={`Remove ${itemLabel(item)}`}>
                    Remove
                  </button>
                </div>
                <div className="edit-preview">{renderItem(item)}</div>
              </div>
            ))}
          </ReactGridLayout>
        )}
      </div>
    </div>
  );
}
