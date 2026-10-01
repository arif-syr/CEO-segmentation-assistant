import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "./api.js";
import { addPoint, clickRequest, emptySession, withResult } from "./clickSession.js";
import { imageFrame } from "./frame.js";
import ImageList from "./components/ImageList.jsx";
import MapView from "./components/MapView.jsx";
import SegmentPanel from "./components/SegmentPanel.jsx";

const MODE_KEYS = { 1: "select", 2: "click", 3: "draw" };

export default function App() {
  const [health, setHealth] = useState(null);
  const [images, setImages] = useState([]);
  const [imageId, setImageId] = useState(null);
  const [annotations, setAnnotations] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const [mode, setMode] = useState("select");
  const [label, setLabel] = useState("field");
  const [pointMode, setPointMode] = useState("include");
  const [session, setSession] = useState(emptySession);

  const image = images.find((i) => i.image_id === imageId) ?? null;
  const frame = useMemo(() => {
    if (!image) return null;
    try {
      return imageFrame(image);
    } catch (error) {
      setMessage(error.message);
      return null;
    }
  }, [image]);
  const selected = useMemo(
    () => annotations?.features.find((f) => f.id === selectedId)?.properties ?? null,
    [annotations, selectedId]
  );
  const modelReady = health?.status === "ready";

  const report = useCallback((error) => setMessage(error.message ?? String(error)), []);

  // run an API action with a busy flag and error reporting
  const run = useCallback(
    async (text, action) => {
      setBusy(true);
      setMessage(text);
      try {
        const result = await action();
        setMessage("");
        return result;
      } catch (error) {
        report(error);
        return undefined;
      } finally {
        setBusy(false);
      }
    },
    [report]
  );

  const refreshImages = useCallback(
    () => api.listImages().then(setImages).catch(report),
    [report]
  );
  const refreshAnnotations = useCallback(() => {
    if (!imageId) return Promise.resolve();
    return api.annotationsGeojson(imageId).then(setAnnotations).catch(report);
  }, [imageId, report]);

  useEffect(() => {
    const poll = () => api.health().then(setHealth).catch(() => setHealth({ status: "down" }));
    poll();
    const timer = setInterval(poll, 10000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    refreshImages();
  }, [refreshImages]);

  useEffect(() => {
    setAnnotations(null);
    setSelectedId(null);
    setSession(emptySession);
    refreshAnnotations();
  }, [refreshAnnotations]);

  const newObject = useCallback(() => setSession(emptySession), []);

  const handleMapClick = useCallback(
    async (coordinate, { exclude }) => {
      if (busy) return;
      if (!modelReady) {
        setMessage("The model is not ready yet; see the status at the top right.");
        return;
      }
      const include = !exclude && pointMode === "include";
      const next = addPoint(session, frame.pointToApi(coordinate), coordinate, include);
      setSession(next);
      const result = await run("Outlining…", () =>
        api.segmentClick(clickRequest(next, imageId, label))
      );
      if (!result) {
        setSession(session); // drop the point that failed
        return;
      }
      setSession(withResult(next, result.annotation_id));
      await refreshAnnotations();
      setSelectedId(result.annotation_id);
    },
    [busy, modelReady, pointMode, session, frame, imageId, label, run, refreshAnnotations]
  );

  const handleModify = useCallback(
    async (id, geometry) => {
      await run("Saving shape…", () =>
        api.updateAnnotation(id, { geometry, edit_method: "vertex_edit" })
      );
      await refreshAnnotations();
    },
    [run, refreshAnnotations]
  );

  const handleDraw = useCallback(
    async (geometry) => {
      const created = await run("Saving outline…", () =>
        api.createAnnotation({ image_id: imageId, geometry, label })
      );
      await refreshAnnotations();
      if (created) {
        setSelectedId(created.annotation_id);
        setMode("select");
      }
    },
    [run, imageId, label, refreshAnnotations]
  );

  const review = useCallback(
    async (fields, text) => {
      if (!selectedId) return;
      await run(text, () => api.updateAnnotation(selectedId, fields));
      if (fields.status) newObject();
      await refreshAnnotations();
    },
    [selectedId, run, newObject, refreshAnnotations]
  );
  const accept = useCallback(
    () => review({ status: "accepted", label: label || undefined }, "Accepting…"),
    [review, label]
  );
  const reject = useCallback(() => review({ status: "rejected" }, "Rejecting…"), [review]);
  const relabel = useCallback(() => review({ label }, "Relabeling…"), [review, label]);

  // keyboard shortcuts (ignored while typing in a field)
  useEffect(() => {
    const onKey = (event) => {
      if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
      if (MODE_KEYS[event.key]) setMode(MODE_KEYS[event.key]);
      else if (event.key === "Escape") newObject();
      else if (event.key === "a" && selectedId) accept();
      else if (event.key === "r" && selectedId) reject();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [newObject, accept, reject, selectedId]);

  return (
    <div className="app">
      <header>
        <h1>Segmentation Assistant</h1>
        <span className={`health ${health?.status ?? "unknown"}`}>
          model: {health?.status ?? "…"}
          {health?.error ? ` (${health.error})` : ""}
        </span>
      </header>
      <aside className="left">
        <h2>Images</h2>
        <ImageList images={images} selectedId={imageId} onSelect={setImageId} />
      </aside>
      <main>
        {image ? (
          <MapView
            image={image}
            frame={frame}
            annotations={annotations}
            selectedId={selectedId}
            onSelect={setSelectedId}
            mode={mode}
            clickPoints={session.points}
            onMapClick={handleMapClick}
            onModify={handleModify}
            onDraw={handleDraw}
          />
        ) : (
          <p className="muted center">Pick an image on the left.</p>
        )}
      </main>
      <aside className="right">
        {image && (
          <SegmentPanel
            mode={mode}
            onMode={setMode}
            label={label}
            onLabel={setLabel}
            pointMode={pointMode}
            onPointMode={setPointMode}
            session={session}
            onNewObject={newObject}
            selected={selected}
            onAccept={accept}
            onReject={reject}
            onRelabel={relabel}
            modelReady={modelReady}
          />
        )}
      </aside>
      <footer>{busy ? "Working… " : ""}{message}</footer>
    </div>
  );
}
