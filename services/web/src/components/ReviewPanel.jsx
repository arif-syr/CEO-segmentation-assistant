// Find similar objects, then review proposals one at a time.
import { ORIGINS } from "../review.js";

export default function ReviewPanel({
  label,
  selected,
  useExample,
  onUseExample,
  onFindSimilar,
  modelReady,
  queue,
  currentIndex,
  filters,
  onFilters,
  onStep,
  onAccept,
  onReject,
  onEdit,
  onAcceptAll,
}) {
  const canUseExample = selected?.status === "accepted";
  return (
    <section>
      <h2>Find similar</h2>
      <div className="box">
        <p className="muted small">
          Finds every object like “{label || "…"}” in this image. Results join the review
          queue below.
        </p>
        <label className="check">
          <input type="checkbox" checked={useExample && canUseExample}
                 disabled={!canUseExample}
                 onChange={(e) => onUseExample(e.target.checked)} />
          Also use the selected accepted outline as an example
        </label>
        <div className="row">
          <button className="primary" onClick={onFindSimilar}
                  disabled={!modelReady || (!label && !(useExample && canUseExample))}>
            Find similar
          </button>
        </div>
      </div>

      <h2>Review queue</h2>
      <div className="row">
        <select value={filters.origin}
                onChange={(e) => onFilters({ ...filters, origin: e.target.value, jobId: null })}>
          {Object.entries(ORIGINS).map(([value, text]) => (
            <option key={value} value={value}>{text}</option>
          ))}
        </select>
        <label className="check">
          Min confidence {Math.round(filters.minScore * 100)}%
          <input type="range" min="0" max="1" step="0.05" value={filters.minScore}
                 onChange={(e) => onFilters({ ...filters, minScore: Number(e.target.value) })} />
        </label>
      </div>
      {filters.jobId && (
        <p className="small">
          Showing one sweep only.{" "}
          <button onClick={() => onFilters({ ...filters, jobId: null })}>Show all</button>
        </p>
      )}
      {queue.length === 0 ? (
        <p className="muted small">Nothing to review with these filters.</p>
      ) : (
        <div className="box">
          <div className="row">
            <button onClick={() => onStep(-1)} title="Shortcut: P">Previous</button>
            <span className="muted small grow">
              {currentIndex >= 0 ? `${currentIndex + 1} of ${queue.length}` : `${queue.length} waiting`}
            </span>
            <button onClick={() => onStep(1)} title="Shortcut: N">Next</button>
          </div>
          <div className="row">
            <button className="primary" onClick={onAccept} disabled={currentIndex < 0}
                    title="Shortcut: A">Accept as “{label}”</button>
            <button className="danger" onClick={onReject} disabled={currentIndex < 0}
                    title="Shortcut: R">Reject</button>
            <button onClick={onEdit} disabled={currentIndex < 0}>Edit shape</button>
          </div>
          <button onClick={onAcceptAll}>Accept all {queue.length} shown</button>
        </div>
      )}
    </section>
  );
}
