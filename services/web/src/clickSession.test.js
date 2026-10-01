import { describe, expect, it } from "vitest";
import { addPoint, clickRequest, emptySession, withResult } from "./clickSession.js";

describe("click session", () => {
  it("first click has no prior and one include point", () => {
    const s = addPoint(emptySession, [10, 20], [10, 30], true);
    expect(clickRequest(s, "img", "field")).toEqual({
      imageId: "img",
      label: "field",
      priorId: null,
      points: [{ x: 10, y: 20, label: 1 }],
    });
  });

  it("later clicks send every point plus the previous result", () => {
    let s = withResult(addPoint(emptySession, [1, 1], [1, 1], true), "a1");
    s = addPoint(s, [5, 5], [5, 5], false);
    const req = clickRequest(s, "img", "field");
    expect(req.priorId).toBe("a1");
    expect(req.points.map((p) => p.label)).toEqual([1, 0]);
  });

  it("does not leak map coordinates into the API request", () => {
    const s = addPoint(emptySession, [1, 2], [9, 9], true);
    expect(clickRequest(s, "i", "x").points[0]).not.toHaveProperty("mapCoordinate");
  });
});
