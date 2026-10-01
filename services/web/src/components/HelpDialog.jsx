// The "?" box: the workflow and every shortcut in one place.
const SHORTCUTS = [
  ["1", "Open saved: click a saved outline to edit its shape or label"],
  ["2", "Box: drag a rectangle; SAM outlines the object inside"],
  ["3", "Click: click an object; SAM outlines it"],
  ["4", "Draw: draw an outline by hand (double-click to finish)"],
  ["5", "Area: drag a rectangle to mark a labeled area (Areas tab)"],
  ["E", "While editing: edit corners"],
  ["F", "While editing: refine with clicks (Alt+click excludes)"],
  ["H", "While editing: fill holes on/off"],
  ["Delete", "Remove the selected corner (or Alt+click a corner)"],
  ["Ctrl+Z", "Undo the last corner edit"],
  ["Enter", "Save the outline with its label"],
  ["Esc", "Cancel / close the outline"],
  ["N / P", "Suggestions tab: next / previous suggestion"],
  ["A / X", "Suggestions tab: accept / reject the current suggestion"],
  ["?", "Show this help"],
];

export default function HelpDialog({ onClose }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="row between">
          <h1>How to use the Segmentation Assistant</h1>
          <button onClick={onClose}>Close</button>
        </div>
        <ol className="steps">
          <li><b>Pick an image</b> on the left (upload one, or put files in data/images/ and
            press Rescan).</li>
          <li><b>Mark one object.</b> Use <b>Box</b> (best for small fields or blurry
            imagery), <b>Click</b>, or <b>Draw</b> on the Outline tab.</li>
          <li><b>Adjust the outline.</b> Corners are white dots: drag one to move it, click an
            edge to add one, click one and press Delete to remove it. Fill holes and smoothing
            redo the outline from SAM's original. Refine with clicks lets SAM try again.</li>
          <li><b>Label and save.</b> Type or pick a label and press Save (Enter). SAM's
            original outline is kept next to your version.</li>
          <li><b>Mark the image complete</b> for a label (left panel) once every one of them
            is outlined. Training only uses complete images.</li>
        </ol>
        <p className="muted small">Other tabs: <b>Suggestions</b> finds similar objects for you
          to accept or reject one by one; <b>Sweep</b> searches the whole image for a label;
          <b>Areas</b> marks rectangles that are fully outlined, for review; <b>Table</b> lists
          every outline.</p>
        <h2>Shortcuts</h2>
        <table className="table">
          <tbody>
            {SHORTCUTS.map(([key, text]) => (
              <tr key={key}><td><kbd>{key}</kbd></td><td>{text}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
