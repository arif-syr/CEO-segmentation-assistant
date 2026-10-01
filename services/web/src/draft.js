// The outline being worked on ("draft"): one object at a time.
//
// A draft comes from the model (box or clicks), from a saved outline opened
// for editing, or from a suggestion. Edits are kept locally with an undo
// history and only written to the API on Save. Geometry is a GeoJSON
// MultiPolygon in map coordinates.

export function newDraft({ annotationId, geometry, kind, label, box = null, points = [],
                           cleanup = { fill_holes: false, smoothing: "off" } }) {
  return {
    annotationId,
    kind, // "model" (new, unsaved), "saved" (an accepted outline), "suggestion"
    label,
    geometry,
    history: [],
    dirty: false,
    selectedVertex: null,
    box, // the box prompt in API coordinates, reused by refinement clicks
    points, // refinement clicks so far: [{x, y, label, mapCoordinate}]
    cleanup,
  };
}

export function edit(draft, geometry) {
  return {
    ...draft,
    history: [...draft.history, draft.geometry],
    geometry,
    dirty: true,
    selectedVertex: null,
  };
}

export function undo(draft) {
  if (!draft.history.length) return draft;
  const history = draft.history.slice(0, -1);
  return {
    ...draft,
    geometry: draft.history[draft.history.length - 1],
    history,
    dirty: history.length > 0,
    selectedVertex: null,
  };
}

function asMulti(geometry) {
  return geometry.type === "Polygon"
    ? { type: "MultiPolygon", coordinates: [geometry.coordinates] }
    : geometry;
}

// every corner, with its address [polygon, ring, index]; the closing
// duplicate of each ring is skipped
export function vertices(geometry) {
  const out = [];
  asMulti(geometry).coordinates.forEach((polygon, p) =>
    polygon.forEach((ring, r) =>
      ring.slice(0, -1).forEach((coordinate, i) => out.push({ ref: [p, r, i], coordinate }))
    )
  );
  return out;
}

export function nearestVertex(geometry, [x, y], tolerance) {
  let best = null;
  for (const v of vertices(geometry)) {
    const d = Math.hypot(v.coordinate[0] - x, v.coordinate[1] - y);
    if (d <= tolerance && (!best || d < best.distance)) best = { ...v, distance: d };
  }
  return best?.ref ?? null;
}

export function vertexAt(geometry, [p, r, i]) {
  return asMulti(geometry).coordinates[p]?.[r]?.[i] ?? null;
}

// Remove one corner. Returns null when the ring would get fewer than three
// corners (the caller says why instead of breaking the shape).
export function deleteVertex(geometry, [p, r, i]) {
  const multi = asMulti(geometry);
  const ring = multi.coordinates[p][r].slice(0, -1);
  if (ring.length <= 3) return null;
  ring.splice(i, 1);
  const closed = [...ring, ring[0]];
  const coordinates = multi.coordinates.map((polygon, pi) =>
    pi !== p ? polygon : polygon.map((rg, ri) => (ri === r ? closed : rg))
  );
  return { type: "MultiPolygon", coordinates };
}

export function holeCount(geometry) {
  return asMulti(geometry).coordinates.reduce((n, polygon) => n + polygon.length - 1, 0);
}

export function cornerCount(geometry) {
  return vertices(geometry).length;
}

// [xmin, ymin, xmax, ymax] in API coordinates from a drawn box (map coords)
export function boxToApi(extent, pointToApi) {
  const [x0, y0, x1, y1] = extent;
  const corners = [[x0, y0], [x1, y1]].map(pointToApi);
  const xs = corners.map((c) => c[0]);
  const ys = corners.map((c) => c[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

// [minx, miny, maxx, maxy] of a geometry
export function extentOf(geometry) {
  const xs = [];
  const ys = [];
  for (const { coordinate } of vertices(geometry)) {
    xs.push(coordinate[0]);
    ys.push(coordinate[1]);
  }
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
