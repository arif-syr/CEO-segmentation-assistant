// Full-image sweeps: SAM-3 finds every object of a label across the whole
// image, tile by tile, without shrinking it. Results join the review queue.
import { useState } from "react";

export default function SweepPanel({
  image,
  label,
  modelReady,
  job,
  onStart,
  sweeps,
  onReview,
  onDiscard,
}) {
  const [tileSize, setTileSize] = useState(1024);
  const [overlap, setOverlap] = useState(128);
  const running = job && (job.status === "queued" || job.status === "running");
  const georeferenced = image.kind === "geotiff" && image.crs;

  return (
    <section>
      <p className="explain">
        A sweep searches the entire image for one label, piece by piece, without shrinking
        it. Results become suggestions (Suggestions tab). Best for objects SAM recognizes by
        name, like buildings or water.
      </p>
      <h2>Sweep the whole image</h2>
      <div className="box">
        {!georeferenced ? (
          <p className="muted small">Sweeps need a georeferenced GeoTIFF.</p>
        ) : (
          <>
            <p className="muted small">
              Looks for every “{label || "…"}” across the image in overlapping tiles. Can take
              minutes. Results have no confidence scores.
            </p>
            <div className="row">
              <label className="field inline">
                Tile size
                <input type="number" min="256" step="128" value={tileSize}
                       onChange={(e) => setTileSize(Number(e.target.value))} />
              </label>
              <label className="field inline">
                Overlap
                <input type="number" min="0" step="32" value={overlap}
                       onChange={(e) => setOverlap(Number(e.target.value))} />
              </label>
            </div>
            <button className="primary" disabled={!modelReady || !label || running}
                    onClick={() => onStart({ tileSize, overlap })}>
              {running ? "Sweep running…" : `Sweep for “${label}”`}
            </button>
          </>
        )}
        {job && (
          <p className="small">
            Last sweep: <b>{job.status}</b>
            {job.result?.annotation_count != null && ` · ${job.result.annotation_count} outlines`}
            {job.error && ` · ${job.error}`}
            {job.result?.ingest_error && ` · ${job.result.ingest_error}`}
          </p>
        )}
      </div>

      <h2>Sweeps on this image</h2>
      {sweeps.length === 0 ? (
        <p className="muted small">None yet.</p>
      ) : (
        <ul className="plain">
          {sweeps.map((s) => (
            <li key={s.jobId} className="box">
              <div><b>{s.label}</b> <span className="muted small">{s.jobId.slice(0, 8)}</span></div>
              <div className="small muted">
                {s.proposed} to review · {s.accepted} accepted · {s.rejected} rejected
              </div>
              <div className="row">
                <button onClick={() => onReview(s.jobId)} disabled={!s.proposed}>Review</button>
                <button className="danger" onClick={() => onDiscard(s)} disabled={!s.proposed}>
                  Discard unreviewed
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
