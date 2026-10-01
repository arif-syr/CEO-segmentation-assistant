import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "./api.js";
import { addPoint, clickRequest, emptySession, withResult } from "./clickSession.js";
import { imageFrame } from "./frame.js";
import ImageList from "./components/ImageList.jsx";
import MapView from "./components/MapView.jsx";
import ReviewPanel from "./components/ReviewPanel.jsx";
import SegmentPanel from "./components/SegmentPanel.jsx";
import { nextId, reviewQueue } from "./review.js";

const MODE_KEYS = { 1: "select", 2: "click", 3: "draw" };
const TABS = { outline: "Outline", review: "Review" };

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

  const [tab, setTab] = useState("outline");
  const [filters, setFilters] = useState({ origin: "all", minScore: 0 });
  const [useExample, setUseExample] = useState(true);
  const [focus, setFocus] = useState(null);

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
  const queue = useMemo(() => reviewQueue(annotations, filters), [annotations, filters]);
  const currentIndex = queue.indexOf(selectedId);

  const show = useCallback((id) => {
    setSelectedId(id);
    if (id) setFocus({ id, nonce: Date.now() });
  }, []);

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

  // --- review queue -------------------------------------------------------

  const step = useCallback((direction) => show(nextId(queue, selectedId, direction)), [
    queue, selectedId, show,
  ]);

  const reviewCurrent = useCallback(
    async (fields) => {
      if (currentIndex < 0) return;
      const rest = queue.filter((id) => id !== selectedId);
      const following = rest[currentIndex] ?? rest[0] ?? null;
      await run("Saving…", () => api.updateAnnotation(selectedId, fields));
      await refreshAnnotations();
      show(following);
    },
    [currentIndex, queue, selectedId, run, refreshAnnotations, show]
  );

  const acceptAll = useCallback(async () => {
    if (!window.confirm(`Accept all ${queue.length} proposals shown as “${label}”?`)) return;
    await run(`Accepting ${queue.length}…`, async () => {
      for (let i = 0; i < queue.length; i += 10) {
        await Promise.all(
          queue.slice(i, i + 10).map((id) =>
            api.updateAnnotation(id, { status: "accepted", label })
          )
        );
      }
    });
    await refreshAnnotations();
  }, [queue, label, run, refreshAnnotations]);

  const findSimilar = useCallback(async () => {
    const exampleIds = useExample && selected?.status === "accepted" ? [selectedId] : [];
    const result = await run("Finding similar objects…", () =>
      api.findSimilar({ imageId, text: label, exampleIds })
    );
    if (!result) return;
    await refreshAnnotations();
    setFilters({ origin: "similar", minScore: 0 });
    setMessage(`Found ${result.instances.length} candidate(s).`);
    const best = [...result.instances].sort((a, b) => (b.score ?? 0) - (a.score ?? 0))[0];
    show(best?.annotation_id ?? null);
  }, [useExample, selected, selectedId, run, imageId, label, refreshAnnotations, show]);

  // keyboard shortcuts (ignored while typing in a field)
  useEffect(() => {
    const onKey = (event) => {
      if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
      const inReview = tab === "review";
      if (MODE_KEYS[event.key]) setMode(MODE_KEYS[event.key]);
      else if (event.key === "Escape") newObject();
      else if (event.key === "a" && selectedId) {
        inReview ? reviewCurrent({ status: "accepted", label }) : accept();
      } else if (event.key === "r" && selectedId) {
        inReview ? reviewCurrent({ status: "rejected" }) : reject();
      } else if (inReview && event.key === "n") step(1);
      else if (inReview && event.key === "p") step(-1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tab, newObject, accept, reject, reviewCurrent, step, selectedId, label]);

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
            focus={focus}
          />
        ) : (
          <p className="muted center">Pick an image on the left.</p>
        )}
      </main>
      <aside className="right">
        {image && (
          <nav className="tabs">
            {Object.entries(TABS).map(([value, text]) => (
              <button key={value} className={tab === value ? "active" : ""}
                      onClick={() => setTab(value)}>
                {text}{value === "review" && queue.length ? ` (${queue.length})` : ""}
              </button>
            ))}
          </nav>
        )}
        {image && tab === "review" && (
          <ReviewPanel
            label={label}
            selected={selected}
            useExample={useExample}
            onUseExample={setUseExample}
            onFindSimilar={findSimilar}
            modelReady={modelReady}
            queue={queue}
            currentIndex={currentIndex}
            filters={filters}
            onFilters={setFilters}
            onStep={step}
            onAccept={() => reviewCurrent({ status: "accepted", label })}
            onReject={() => reviewCurrent({ status: "rejected" })}
            onEdit={() => { setMode("select"); setTab("outline"); }}
            onAcceptAll={acceptAll}
          />
        )}
        {image && tab === "outline" && (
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
