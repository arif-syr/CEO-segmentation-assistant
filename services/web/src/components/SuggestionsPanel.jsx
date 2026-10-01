// Suggestions: let SAM find objects like the current label (and optionally
// like a saved outline), then go through them one at a time.
import { ORIGINS } from "../review.js";

export default function SuggestionsPanel({
  label, exampleId, useExample, onUseExample, onFindSimilar, modelReady,
  queue, currentIndex, filters, onFilters, onStep, onAccept, onReject, onEdit, onAcceptAll,
}) {
  return (
    <section>
      <p className="explain">
        SAM looks for every “{label || "…"}” in the image. Each result is a suggestion: accept
        it, reject it, or open it to fix the shape. Suggestions show on the map in dashed
        yellow while this tab is open.
      </p>
      <h2>Find similar</h2>
      <div className="box">
        <label className="check" title="Open a saved outline first (tool 1) to use it as the example">
          <input type="checkbox" checked={useExample && Boolean(exampleId)}
                 disabled={!exampleId} onChange={(e) => onUseExample(e.target.checked)} />
          Also use the open saved outline as an example
        </label>
        <button className="primary" onClick={onFindSimilar}
                disabled={!modelReady || !label.trim()}
                title="Search this image for objects like the label (and example)">
          Find more “{label || "…"}”
        </button>
      </div>

      <h2>Suggestions to review</h2>
      <div className="row">
        <select value={filters.origin} title="Where the suggestions came from"
                onChange={(e) => onFilters({ ...filters, origin: e.target.value, jobId: null })}>
          {Object.entries(ORIGINS).map(([value, text]) => (
            <option key={value} value={value}>{text}</option>
          ))}
        </select>
        <label className="check" title="Hide suggestions the model is less sure about">
          Min confidence {Math.round(filters.minScore * 100)}%
          <input type="range" min="0" max="1" step="0.05" value={filters.minScore}
                 onChange={(e) => onFilters({ ...filters, minScore: Number(e.target.value) })} />
        </label>
      </div>
      {filters.jobId && (
        <p className="small">
          One sweep only.{" "}
          <button className="small-button" onClick={() => onFilters({ ...filters, jobId: null })}>
            Show all
          </button>
        </p>
      )}
      {queue.length === 0 ? (
        <p className="muted small">Nothing to review.</p>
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
                    title="Save it as the current label (shortcut: A)">Accept as “{label}”</button>
            <button className="danger" onClick={onReject} disabled={currentIndex < 0}
                    title="Shortcut: X">Reject</button>
            <button onClick={onEdit} disabled={currentIndex < 0}
                    title="Open it on the Outline tab to fix the shape">Fix shape</button>
          </div>
          <button onClick={onAcceptAll} title="Accept every suggestion in this list">
            Accept all {queue.length}
          </button>
        </div>
      )}
    </section>
  );
}
