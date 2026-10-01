// The OpenLayers map: the selected image plus its outlines.
//
// The map object is created once; layers and view are swapped when the image
// changes. Everything is in the image's own coordinates (see frame.js).
import { useEffect, useRef } from "react";
import Map from "ol/Map.js";
import View from "ol/View.js";
import GeoJSON from "ol/format/GeoJSON.js";
import ImageLayer from "ol/layer/Image.js";
import TileLayer from "ol/layer/WebGLTile.js";
import VectorLayer from "ol/layer/Vector.js";
import GeoTIFF from "ol/source/GeoTIFF.js";
import ImageStatic from "ol/source/ImageStatic.js";
import VectorSource from "ol/source/Vector.js";
import { defaults as defaultControls, ScaleLine } from "ol/control.js";
import "ol/ol.css";

import { api } from "../api.js";
import { collectionToMap } from "../frame.js";
import { annotationStyle } from "../styles.js";

const format = new GeoJSON();

export default function MapView({ image, frame, annotations, selectedId, onSelect }) {
  const target = useRef(null);
  const mapRef = useRef(null);
  const vectorRef = useRef(new VectorSource());
  const selectedRef = useRef(selectedId);

  // create the map once
  useEffect(() => {
    const vectorLayer = new VectorLayer({
      source: vectorRef.current,
      style: (feature) => annotationStyle(feature, selectedRef.current),
      zIndex: 10,
    });
    const map = new Map({
      target: target.current,
      layers: [vectorLayer],
      controls: defaultControls().extend([new ScaleLine()]),
    });
    mapRef.current = map;
    return () => map.setTarget(undefined);
  }, []);

  // image layer + view for the selected image
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !image || !frame) return;
    let layer;
    let cancelled = false;

    if (frame.georeferenced) {
      const source = new GeoTIFF({
        sources: [{ url: api.displayUrl(image.image_id), nodata: 0 }],
        projection: frame.projection,
        convertToRGB: false,
        interpolate: false,
      });
      layer = new TileLayer({ source });
      source.getView().then((viewOptions) => {
        if (cancelled) return;
        const view = new View({ projection: frame.projection, constrainResolution: false });
        map.setView(view);
        view.fit(viewOptions.extent);
      });
    } else {
      layer = new ImageLayer({
        source: new ImageStatic({
          url: api.displayUrl(image.image_id),
          imageExtent: frame.extent,
          projection: frame.projection,
          interpolate: false,
        }),
      });
      const view = new View({ projection: frame.projection });
      map.setView(view);
      view.fit(frame.extent);
    }
    map.getLayers().insertAt(0, layer);
    return () => {
      cancelled = true;
      map.removeLayer(layer);
    };
  }, [image, frame]);

  // outlines
  useEffect(() => {
    const source = vectorRef.current;
    source.clear();
    if (!annotations || !frame) return;
    const features = format.readFeatures(collectionToMap(annotations, frame));
    source.addFeatures(features);
  }, [annotations, frame]);

  // selection highlight + click-to-select
  useEffect(() => {
    selectedRef.current = selectedId;
    vectorRef.current.changed();
  }, [selectedId]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !onSelect) return;
    const handler = (event) => {
      const hit = map.forEachFeatureAtPixel(event.pixel, (f) => f, {
        layerFilter: (l) => l.getSource() === vectorRef.current,
      });
      onSelect(hit ? hit.getId() : null);
    };
    map.on("singleclick", handler);
    return () => map.un("singleclick", handler);
  }, [onSelect]);

  return <div ref={target} className="map" />;
}
