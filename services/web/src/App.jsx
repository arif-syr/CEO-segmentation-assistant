import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "./api.js";
import { imageFrame } from "./frame.js";
import ImageList from "./components/ImageList.jsx";
import MapView from "./components/MapView.jsx";

export default function App() {
  const [health, setHealth] = useState(null);
  const [images, setImages] = useState([]);
  const [imageId, setImageId] = useState(null);
  const [annotations, setAnnotations] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [message, setMessage] = useState("");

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

  const report = useCallback((error) => setMessage(error.message ?? String(error)), []);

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
    refreshAnnotations();
  }, [refreshAnnotations]);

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
          />
        ) : (
          <p className="muted center">Pick an image on the left.</p>
        )}
      </main>
      <footer>{message}</footer>
    </div>
  );
}
