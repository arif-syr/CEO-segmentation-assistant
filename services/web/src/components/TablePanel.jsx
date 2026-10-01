// Every outline on this image as a table: filter by status, jump to one,
// assign its training split, or reject it.
import { useState } from "react";

const SPLITS = ["unassigned", "train", "val", "test"];

function percent(value) {
  return value == null ? "–" : `${Math.round(value * 100)}%`;
}

export default function TablePanel({ annotations, selectedId, onShow, onUpdate, onDelete }) {
  const [status, setStatus] = useState("all");
  const rows = (annotations?.features ?? []).filter(
    (f) => status === "all" || f.properties.status === status
  );
  return (
    <section>
      <p className="explain">Every outline on this image. Click a row to open it on the
        map. ✕ rejects it (kept as a training example), 🗑 deletes it for good.</p>
      <div className="row between">
        <h2>Outlines ({rows.length})</h2>
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          {["all", "proposed", "accepted", "rejected"].map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      <table className="table">
        <thead>
          <tr><th>Label</th><th>Status</th><th>Conf.</th><th>Split</th><th /></tr>
        </thead>
        <tbody>
          {rows.map((f) => (
            <tr key={f.id} className={f.id === selectedId ? "selected" : ""}
                onClick={() => onShow(f.id)}
                title={`${f.properties.source} · ${f.properties.edit_method ?? ""}`}>
              <td>{f.properties.label}</td>
              <td className={`status ${f.properties.status}`}>{f.properties.status}</td>
              <td>{percent(f.properties.score)}</td>
              <td onClick={(e) => e.stopPropagation()}>
                <select value={f.properties.split}
                        onChange={(e) => onUpdate(f.id, { split: e.target.value })}>
                  {SPLITS.map((s) => <option key={s}>{s}</option>)}
                </select>
              </td>
              <td onClick={(e) => e.stopPropagation()}>
                <div className="row tight nowrap">
                  {f.properties.status !== "rejected" && (
                    <button className="small-button" title="Reject (keep as a training example)"
                            onClick={() => onUpdate(f.id, { status: "rejected" })}>✕</button>
                  )}
                  <button className="danger small-button" title="Delete for good"
                          onClick={() => onDelete(f.id)}>🗑</button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
