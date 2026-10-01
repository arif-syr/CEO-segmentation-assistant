// The object currently being outlined with clicks.
//
// Every click adds a point and asks SAM-3 again with all points so far plus
// the previous result (`priorId`), so each click refines the same outline.
// "New object" starts over.

export const emptySession = { points: [], priorId: null };

export function addPoint(session, apiXY, mapCoordinate, include) {
  return {
    ...session,
    points: [
      ...session.points,
      { x: apiXY[0], y: apiXY[1], label: include ? 1 : 0, mapCoordinate },
    ],
  };
}

export function clickRequest(session, imageId, label) {
  return {
    imageId,
    label,
    priorId: session.priorId,
    points: session.points.map(({ x, y, label: l }) => ({ x, y, label: l })),
  };
}

export function withResult(session, annotationId) {
  return { ...session, priorId: annotationId };
}
