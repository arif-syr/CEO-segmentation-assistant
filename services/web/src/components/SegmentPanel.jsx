// Right panel: tools, label, and the selected outline's details and actions.
const TOOLS = [
  ["select", "Select / edit", "1"],
  ["click", "Click to outline", "2"],
  ["draw", "Draw by hand", "3"],
];

function percent(value) {
  return value == null ? "–" : `${Math.round(value * 100)}%`;
}

export default function SegmentPanel({
  mode,
  onMode,
  label,
  onLabel,
  pointMode,
  onPointMode,
  session,
  onNewObject,
  selected,
  onAccept,
  onReject,
  onRelabel,
  modelReady,
}) {
  return (
    <section>
      <h2>Tools</h2>
      <div className="row">
        {TOOLS.map(([value, text, key]) => (
          <button key={value} className={mode === value ? "active" : ""}
                  onClick={() => onMode(value)} title={`Shortcut: ${key}`}>
            {text}
          </button>
        ))}
      </div>

      <label className="field">
        Label
        <input value={label} onChange={(e) => onLabel(e.target.value)} />
      </label>

      {mode === "click" && (
        <div className="box">
          <div className="row">
            <button className={pointMode === "include" ? "active" : ""}
                    onClick={() => onPointMode("include")}>Include</button>
            <button className={pointMode === "exclude" ? "active" : ""}
                    onClick={() => onPointMode("exclude")}>Exclude</button>
            <button onClick={onNewObject} title="Shortcut: Esc">New object</button>
          </div>
          <p className="muted small">
            Click inside the object. More clicks refine the same outline; Alt+click
            excludes an area. {session.points.length} point(s) so far.
            {!modelReady && " The model is not ready yet."}
          </p>
        </div>
      )}
      {mode === "draw" && (
        <p className="muted small">Click corners, double-click to finish. Saved as accepted.</p>
      )}
      {mode === "select" && (
        <p className="muted small">Click an outline to select it, then drag its corners to edit.</p>
      )}

      <h2>Selected outline</h2>
      {selected ? (
        <div className="box">
          <dl className="details">
            <dt>Label</dt><dd>{selected.label}</dd>
            <dt>Status</dt><dd className={`status ${selected.status}`}>{selected.status}</dd>
            <dt>Made by</dt><dd>{selected.source} ({selected.edit_method ?? "–"})</dd>
            <dt>Model confidence</dt><dd>{percent(selected.score)}</dd>
            <dt>Unchanged from model</dt><dd>{percent(selected.edit_iou)}</dd>
          </dl>
          <div className="row">
            <button className="primary" onClick={onAccept} title="Shortcut: A">Accept</button>
            <button className="danger" onClick={onReject} title="Shortcut: R">Reject</button>
            <button onClick={onRelabel} disabled={!label || label === selected.label}>
              Set label to “{label}”
            </button>
          </div>
        </div>
      ) : (
        <p className="muted small">Nothing selected.</p>
      )}
    </section>
  );
}
