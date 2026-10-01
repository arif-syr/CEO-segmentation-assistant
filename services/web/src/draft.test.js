import { describe, expect, it } from "vitest";
import {
  boxToApi, cornerCount, deleteVertex, edit, extentOf, holeCount, nearestVertex, newDraft, undo,
  vertexAt, vertices,
} from "./draft.js";

const square = {
  type: "MultiPolygon",
  coordinates: [[[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]],
};
const withHole = {
  type: "MultiPolygon",
  coordinates: [[
    [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
    [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]],
  ]],
};

describe("draft history", () => {
  it("edit then undo restores the previous shape", () => {
    const d = newDraft({ annotationId: "a", geometry: square, kind: "model", label: "field" });
    const moved = edit(d, withHole);
    expect(moved.dirty).toBe(true);
    const back = undo(moved);
    expect(back.geometry).toBe(square);
    expect(back.dirty).toBe(false);
    expect(undo(back)).toBe(back); // nothing left to undo
  });
});

describe("corners", () => {
  it("lists corners without closing duplicates", () => {
    expect(vertices(square)).toHaveLength(4);
    expect(cornerCount(withHole)).toBe(8);
    expect(holeCount(withHole)).toBe(1);
  });

  it("finds the nearest corner within tolerance", () => {
    expect(nearestVertex(square, [9.5, 0.4], 1)).toEqual([0, 0, 1]);
    expect(nearestVertex(square, [5, 5], 1)).toBe(null);
    expect(vertexAt(square, [0, 0, 2])).toEqual([10, 10]);
  });

  it("deletes a corner and keeps the ring closed", () => {
    const pentagon = {
      type: "MultiPolygon",
      coordinates: [[[[0, 0], [5, -2], [10, 0], [10, 10], [0, 10], [0, 0]]]],
    };
    const removed = deleteVertex(pentagon, [0, 0, 0]);
    const ring = removed.coordinates[0][0];
    expect(ring).toHaveLength(5);
    expect(ring[0]).toEqual(ring[ring.length - 1]);
  });

  it("refuses to go below three corners", () => {
    const triangle = {
      type: "MultiPolygon",
      coordinates: [[[[0, 0], [10, 0], [0, 10], [0, 0]]]],
    };
    expect(deleteVertex(triangle, [0, 0, 1])).toBe(null);
  });
});

describe("boxToApi", () => {
  it("normalizes corners after converting (y may flip)", () => {
    const flip = ([x, y]) => [x, 100 - y];
    expect(boxToApi([10, 20, 30, 40], flip)).toEqual([10, 60, 30, 80]);
  });
});

describe("extentOf", () => {
  it("is the bounding box", () => {
    expect(extentOf(withHole)).toEqual([0, 0, 10, 10]);
  });
});
