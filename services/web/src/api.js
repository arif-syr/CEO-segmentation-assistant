// Thin client for the segmentation API. Every call goes to /api/..., which
// nginx (Docker) or the Vite dev server forwards to the api service.

const BASE = "/api";

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail));
    this.status = status;
  }
}

async function request(path, { method = "GET", body, query } = {}) {
  let url = `${BASE}${path}`;
  if (query) {
    const params = new URLSearchParams(
      Object.entries(query).filter(([, v]) => v !== undefined && v !== null && v !== "")
    );
    if ([...params].length) url += `?${params}`;
  }
  const options = { method, headers: {} };
  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  if (response.status === 204) return null;
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new ApiError(response.status, data?.detail ?? text);
  return data;
}

export const api = {
  health: () => request("/healthz"),

  listImages: () => request("/images"),
  scanImages: () => request("/images/scan", { method: "POST" }),
  uploadImage: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/images/upload", { method: "POST", body: form });
  },
  updateImage: (id, fields) => request(`/images/${id}`, { method: "PUT", body: fields }),
  displayUrl: (imageId) => `${BASE}/images/${imageId}/display`,

  annotationsGeojson: (imageId) =>
    request("/annotations/geojson", { query: { image_id: imageId, crs: "image" } }),
  updateAnnotation: (id, fields) => request(`/annotations/${id}`, { method: "PUT", body: fields }),
  createAnnotation: (body) => request("/annotations", { method: "POST", body }),

  // text and/or accepted outlines used as examples -> every similar object
  findSimilar: ({ imageId, text, exampleIds = [] }) =>
    request("/segment/concept", {
      method: "POST",
      body: {
        image_id: imageId,
        text: text || null,
        exemplars: exampleIds.map((id) => ({ annotation_id: id })),
      },
    }),

  startSweep: ({ imageId, text, tileSize, overlap }) =>
    request("/segment/tiled", {
      method: "POST",
      body: { image_id: imageId, text, tile_size: tileSize, overlap },
    }),
  getJob: (jobId) => request(`/segment/jobs/${jobId}`),
  discardSweep: (jobId) => request(`/segment/jobs/${jobId}/annotations`, { method: "DELETE" }),

  listAreas: ({ imageId, status } = {}) =>
    request("/areas", { query: { image_id: imageId, status } }),
  createArea: ({ imageId, label, geometry }) =>
    request("/areas", { method: "POST", body: { image_id: imageId, label, geometry } }),
  // action: submit | approve | return | reopen
  areaAction: (areaId, action, note) =>
    request(`/areas/${areaId}`, { method: "PUT", body: { action, note: note ?? null } }),
  deleteArea: (areaId) => request(`/areas/${areaId}`, { method: "DELETE" }),

  // points: [{x, y, label}] in the image's own coordinates (label 1 = include)
  segmentClick: ({ imageId, points, label, priorId }) =>
    request("/segment/interactive", {
      method: "POST",
      body: {
        image_id: imageId,
        points,
        label,
        coord_space: "image",
        prior_annotation_id: priorId ?? null,
      },
    }),
};
