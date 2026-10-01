import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "./api.js";
import { addPoint, clickRequest, emptySession, withResult } from "./clickSession.js";
import { imageFrame } from "./frame.js";
import AreasPanel from "./components/AreasPanel.jsx";
import ImageList from "./components/ImageList.jsx";
import MapView from "./components/MapView.jsx";
import ReviewPanel from "./components/ReviewPanel.jsx";
import SegmentPanel from "./components/SegmentPanel.jsx";
import SweepPanel from "./components/SweepPanel.jsx";
import TablePanel from "./components/TablePanel.jsx";
import { nextId, reviewQueue, sweepsIn } from "./review.js";

const MODE_KEYS = { 1: "select", 2: "click", 3: "draw", 4: "area" };
const TABS = {
  outline: "Outline", review: "Review", sweep: "Sweep", areas: "Areas", table: "Table",
};

function basename(path) {
  return path.split("/").pop();
}

// the last sweep started on each image survives a page reload
function rememberedSweep(imageId) {
  try {
    return localStorage.getItem(`sweep:${imageId}`);
  } catch {
    return null;
  }
}
function rememberSweep(imageId, jobId) {
  try {
    localStorage.setItem(`sweep:${imageId}`, jobId);
  } catch {
    /* storage unavailable: the sweep still runs, it is just not remembered */
  }
}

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
  const [job, setJob] = useState(null);
  const [areas, setAreas] = useState([]);
  const [waiting, setWaiting] = useState([]);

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
  const sweeps = useMemo(() => sweepsIn(annotations), [annotations]);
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
  // outlines and area counts change together, so they are reloaded together
  const refreshAnnotations = useCallback(() => {
    const submitted = api.listAreas({ status: "submitted" }).then(setWaiting);
    if (!imageId) return submitted.catch(report);
    return Promise.all([
      api.annotationsGeojson(imageId).then(setAnnotations),
      api.listAreas({ imageId }).then(setAreas),
      submitted,
    ]).catch(report);
  }, [imageId, report]);

  useEffect(() => {
    const poll = () => api.health().then(setHealth).catch(() => setHealth({ status: "down" }));
    poll();
    const timer = setInterval(poll, 10000);
    return () => clearInterval(timer);
  }, []);

  // pick up anything dropped into data/images/ since the last visit
  useEffect(() => {
    api.scanImages().catch(() => {}).finally(refreshImages);
  }, [refreshImages]);

  const scan = useCallback(async () => {
    const result = await run("Scanning data/images/…", () => api.scanImages());
    if (!result) return;
    const notes = [`${result.registered.length} new image(s)`];
    if (result.skipped.length) notes.push(`skipped (not GeoTIFF/PNG): ${result.skipped.join(", ")}`);
    if (result.failed.length) notes.push(`failed: ${result.failed.join("; ")}`);
    setMessage(notes.join(" · "));
    await refreshImages();
  }, [run, refreshImages]);

  const upload = useCallback(async (file) => {
    const created = await run(`Uploading ${file.name}…`, () => api.uploadImage(file));
    await refreshImages();
    if (created) setImageId(created.image_id);
  }, [run, refreshImages]);

  const saveProvenance = useCallback(async (id, fields) => {
    const updated = await run("Saving…", () => api.updateImage(id, fields));
    await refreshImages();
    return Boolean(updated);
  }, [run, refreshImages]);

  const updateOutline = useCallback(async (id, fields) => {
    await run("Saving…", () => api.updateAnnotation(id, fields));
    await refreshAnnotations();
  }, [run, refreshAnnotations]);

  useEffect(() => {
    setAnnotations(null);
    setAreas([]);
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

  // --- sweeps --------------------------------------------------------------

  useEffect(() => {
    setJob(null);
    const jobId = imageId && rememberedSweep(imageId);
    if (jobId) api.getJob(jobId).then(setJob).catch(() => setJob(null));
  }, [imageId]);

  // poll a running sweep; reload outlines when it finishes
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    const timer = setTimeout(async () => {
      try {
        const latest = await api.getJob(job.job_id);
        setJob(latest);
        if (latest.status === "succeeded") {
          await refreshAnnotations();
          setMessage(`Sweep finished: ${latest.result?.annotation_count ?? 0} outlines to review.`);
        }
      } catch (error) {
        report(error);
      }
    }, 3000);
    return () => clearTimeout(timer);
  }, [job, refreshAnnotations, report]);

  const startSweep = useCallback(
    async ({ tileSize, overlap }) => {
      const created = await run("Starting sweep…", () =>
        api.startSweep({ imageId, text: label, tileSize, overlap })
      );
      if (!created) return;
      rememberSweep(imageId, created.job_id);
      setJob({ job_id: created.job_id, status: created.status });
    },
    [run, imageId, label]
  );

  const reviewSweep = useCallback(
    (jobId) => {
      const nextFilters = { origin: "sweep", minScore: 0, jobId };
      setFilters(nextFilters);
      setTab("review");
      show(reviewQueue(annotations, nextFilters)[0] ?? null);
    },
    [annotations, show]
  );

  const discardSweep = useCallback(
    async (sweep) => {
      if (!window.confirm(`Discard ${sweep.proposed} unreviewed outlines from this sweep? ` +
                          "Accepted and rejected ones are kept.")) return;
      const result = await run("Discarding…", () => api.discardSweep(sweep.jobId));
      if (result) setMessage(`Discarded ${result.deleted} outlines.`);
      await refreshAnnotations();
    },
    [run, refreshAnnotations]
  );

  // --- labeled areas -------------------------------------------------------

  const drawArea = useCallback(
    async (geometry) => {
      const created = await run("Saving area…", () =>
        api.createArea({ imageId, label, geometry })
      );
      setMode("select");
      await refreshAnnotations();
      if (created) setMessage(`Area saved. Outline every “${label}” inside it, then submit.`);
    },
    [run, imageId, label, refreshAnnotations]
  );

  const zoomArea = useCallback((area) => {
    setImageId(area.image_id);
    setFocus({ id: area.area_id, kind: "area", nonce: Date.now() });
  }, []);

  const actOnArea = useCallback(
    async (area, action) => {
      if (action === "delete") {
        if (!window.confirm(`Delete this “${area.label}” area? Its outlines are kept.`)) return;
        await run("Deleting area…", () => api.deleteArea(area.area_id));
      } else {
        let note;
        if (action === "return") {
          note = window.prompt("What needs fixing?");
          if (note === null) return;
        }
        await run("Saving…", () => api.areaAction(area.area_id, action, note));
      }
      await refreshAnnotations();
    },
    [run, refreshAnnotations]
  );

  const imageNames = useMemo(
    () => Object.fromEntries(images.map((i) => [i.image_id, basename(i.source_uri)])),
    [images]
  );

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
        <ImageList images={images} selectedId={imageId} onSelect={setImageId}
                   onUpload={upload} onScan={scan} onSaveProvenance={saveProvenance} />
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
            areas={areas}
            onDrawArea={drawArea}
            focus={focus}
          />
        ) : (
          <p className="muted center">Pick an image on the left.</p>
        )}
      </main>
      <aside className="right">
        {image && (
          <label className="field label-field">
            Label for new and accepted outlines
            <input value={label} onChange={(e) => setLabel(e.target.value)} />
          </label>
        )}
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
        {image && tab === "table" && (
          <TablePanel annotations={annotations} selectedId={selectedId}
                      onShow={show} onUpdate={updateOutline} />
        )}
        {image && tab === "areas" && (
          <AreasPanel
            label={label}
            mode={mode}
            onDrawMode={() => setMode(mode === "area" ? "select" : "area")}
            areas={areas}
            waiting={waiting}
            imageNames={imageNames}
            onZoom={zoomArea}
            onAction={actOnArea}
          />
        )}
        {image && tab === "sweep" && (
          <SweepPanel
            image={image}
            label={label}
            modelReady={modelReady}
            job={job}
            onStart={startSweep}
            sweeps={sweeps}
            onReview={reviewSweep}
            onDiscard={discardSweep}
          />
        )}
        {image && tab === "outline" && (
          <SegmentPanel
            mode={mode}
            onMode={setMode}
            label={label}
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
