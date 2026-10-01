// Map styles: one color per review status; the selected outline is drawn
// thicker with its score.
import { Circle, Fill, Stroke, Style, Text } from "ol/style.js";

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

const POINT_STYLES = {
  true: new Style({
    image: new Circle({ radius: 6, fill: new Fill({ color: "#2bb24c" }),
      stroke: new Stroke({ color: "#fff", width: 2 }) }),
  }),
  false: new Style({
    image: new Circle({ radius: 6, fill: new Fill({ color: "#e5484d" }),
      stroke: new Stroke({ color: "#fff", width: 2 }) }),
  }),
};

// click points: green = include, red = exclude
export function pointStyle(feature) {
  return POINT_STYLES[Boolean(feature.get("include"))];
}

export const AREA_COLORS = {
  draft: "#9aa4b2",
  submitted: "#2f7dff",
  approved: "#2bb24c",
  returned: "#e5484d",
};

// labeled areas: dashed outline, colored by review status
export function areaStyle(feature) {
  const color = AREA_COLORS[feature.get("status")] ?? "#9aa4b2";
  return new Style({
    stroke: new Stroke({ color, width: 2, lineDash: [8, 6] }),
    text: new Text({
      text: `${feature.get("label")} (${feature.get("status")})`,
      font: "600 12px system-ui, sans-serif",
      fill: new Fill({ color: "#fff" }),
      stroke: new Stroke({ color: "#000", width: 3 }),
      placement: "line",
      overflow: true,
    }),
  });
}
