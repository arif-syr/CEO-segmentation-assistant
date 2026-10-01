// Map styles: one color per review status; the selected outline is drawn
// thicker with its score.
import { Fill, Stroke, Style, Text } from "ol/style.js";

export const STATUS_COLORS = {
  proposed: "#f5b700",
  accepted: "#2bb24c",
  rejected: "#e5484d",
};

const cache = new Map();

export function annotationStyle(feature, selectedId) {
  const status = feature.get("status") ?? "proposed";
  const selected = feature.getId() === selectedId;
  if (status === "rejected" && !selected) return null; // hidden unless selected
  const key = `${status}:${selected}`;
  let style = cache.get(key);
  if (!style) {
    const color = STATUS_COLORS[status] ?? "#888";
    style = new Style({
      stroke: new Stroke({ color: selected ? "#2f7dff" : color, width: selected ? 3 : 2 }),
      fill: new Fill({ color: `${color}${selected ? "40" : "26"}` }),
    });
    cache.set(key, style);
  }
  if (!selected) return style;
  const score = feature.get("score");
  const text = [feature.get("label"), score == null ? null : score.toFixed(2)]
    .filter(Boolean)
    .join(" · ");
  return [
    style,
    new Style({
      text: new Text({
        text,
        font: "600 12px system-ui, sans-serif",
        fill: new Fill({ color: "#fff" }),
        stroke: new Stroke({ color: "#000", width: 3 }),
        overflow: true,
      }),
    }),
  ];
}
