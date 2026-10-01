// Left panel: registered images with their kind, CRS and provenance.
function basename(path) {
  return path.split("/").pop();
}

export default function ImageList({ images, selectedId, onSelect }) {
  if (!images.length) {
    return <p className="muted">No images yet. Put GeoTIFFs or PNGs in data/images/.</p>;
  }
  return (
    <ul className="image-list">
      {images.map((image) => (
        <li
          key={image.image_id}
          className={image.image_id === selectedId ? "selected" : ""}
          onClick={() => onSelect(image.image_id)}
          title={[image.provider, image.acquired_at, image.license].filter(Boolean).join("\n")}
        >
          <div className="name">{basename(image.source_uri)}</div>
          <div className="meta">
            {image.kind} · {image.crs ?? "pixel space"} · {image.width}×{image.height}
            {image.acquired_at ? ` · ${image.acquired_at}` : ""}
          </div>
        </li>
      ))}
    </ul>
  );
}
