// The OpenLayers map: the selected image, its outlines, and the tools.
//
// The map object is created once; layers and view are swapped when the image
// changes. Everything is in the image's own coordinates (see frame.js).
//
// Tools (`mode`):
//   select  click an outline to select it; drag its corners to edit
//   click   each click is a point for SAM-3 (Alt+click = exclude)
//   draw    draw an outline by hand (double-click to finish)
//   area    drag a rectangle to mark a labeled area
import { useEffect, useRef } from "react";
import Collection from "ol/Collection.js";
import Feature from "ol/Feature.js";
import Map from "ol/Map.js";
import View from "ol/View.js";
import GeoJSON from "ol/format/GeoJSON.js";
import Point from "ol/geom/Point.js";
import Draw from "ol/interaction/Draw.js";
import Modify from "ol/interaction/Modify.js";
import ImageLayer from "ol/layer/Image.js";
import TileLayer from "ol/layer/WebGLTile.js";
import VectorLayer from "ol/layer/Vector.js";
import GeoTIFF from "ol/source/GeoTIFF.js";
import ImageStatic from "ol/source/ImageStatic.js";
import VectorSource from "ol/source/Vector.js";
import { defaults as defaultControls, ScaleLine } from "ol/control.js";
import { buffer, getHeight, getWidth } from "ol/extent.js";
import "ol/ol.css";

import { api } from "../api.js";
import { collectionToMap } from "../frame.js";
import { annotationStyle, areaStyle, pointStyle } from "../styles.js";
import { createBox } from "ol/interaction/Draw.js";

const format = new GeoJSON();

export function geometryToJson(geometry) {
  return format.writeGeometryObject(geometry);
}

export default function MapView({
  image,
  frame,
  annotations,
  selectedId,
  onSelect,
  mode = "select",
  clickPoints = [],
  onMapClick,
  onModify,
  onDraw,
  areas = [],
  onDrawArea,
  focus, // {id, nonce, kind?: "area"}: zoom to that outline/area when nonce changes
}) {
  const target = useRef(null);
  const mapRef = useRef(null);
  const vectorRef = useRef(new VectorSource());
  const pointsRef = useRef(new VectorSource());
  const areasRef = useRef(new VectorSource());
  const selectedRef = useRef(selectedId);
  // latest callbacks, so map listeners never go stale
  const handlers = useRef({});
  handlers.current = { onSelect, onMapClick, onModify, onDraw, onDrawArea, mode };

  // create the map once
  useEffect(() => {
    const map = new Map({
      target: target.current,
      layers: [
        new VectorLayer({
          source: vectorRef.current,
          style: (feature) => annotationStyle(feature, selectedRef.current),
          zIndex: 10,
        }),
        new VectorLayer({ source: areasRef.current, style: areaStyle, zIndex: 5 }),
        new VectorLayer({ source: pointsRef.current, style: pointStyle, zIndex: 20 }),
      ],
      controls: defaultControls().extend([new ScaleLine()]),
    });
    map.on("singleclick", (event) => {
      const { mode, onSelect, onMapClick } = handlers.current;
      if (mode === "click") {
        onMapClick?.(event.coordinate, { exclude: event.originalEvent.altKey });
      } else if (mode === "select") {
        const hit = map.forEachFeatureAtPixel(event.pixel, (f) => f, {
          layerFilter: (l) => l.getSource() === vectorRef.current,
          hitTolerance: 3,
        });
        onSelect?.(hit ? hit.getId() : null);
      }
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
        interpolate: false,
      });
      layer = new TileLayer({ source });
      source.getView().then((viewOptions) => {
        if (cancelled) return;
        const view = new View({ projection: frame.projection });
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
    source.addFeatures(format.readFeatures(collectionToMap(annotations, frame)));
  }, [annotations, frame]);

  // labeled areas
  useEffect(() => {
    const source = areasRef.current;
    source.clear();
    if (!frame) return;
    source.addFeatures(
      areas.map((area) => {
        const feature = format.readFeature({
          type: "Feature",
          geometry: frame.toMap(area.geometry),
          properties: { label: area.label, status: area.status },
        });
        feature.setId(area.area_id);
        return feature;
      })
    );
  }, [areas, frame]);

  // click points of the object being outlined
  useEffect(() => {
    const source = pointsRef.current;
    source.clear();
    source.addFeatures(
      clickPoints.map(
        (p) => new Feature({ geometry: new Point(p.mapCoordinate), include: p.label === 1 })
      )
    );
  }, [clickPoints]);

  useEffect(() => {
    selectedRef.current = selectedId;
    vectorRef.current.changed();
  }, [selectedId]);

  // zoom to an outline on request
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focus?.id) return;
    const source = focus.kind === "area" ? areasRef.current : vectorRef.current;
    const feature = source.getFeatureById(focus.id);
    if (!feature) return;
    const extent = feature.getGeometry().getExtent();
    const size = Math.max(getWidth(extent), getHeight(extent));
    map.getView().fit(buffer(extent, size * 1.5), { duration: 250 });
  }, [focus, annotations, areas]);

  // corner editing of the selected outline (select tool only)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || mode !== "select" || !selectedId) return;
    const feature = vectorRef.current.getFeatureById(selectedId);
    if (!feature) return;
    const modify = new Modify({ features: new Collection([feature]) });
    modify.on("modifyend", () => {
      handlers.current.onModify?.(selectedId, frame.toApi(geometryToJson(feature.getGeometry())));
    });
    map.addInteraction(modify);
    return () => map.removeInteraction(modify);
  }, [mode, selectedId, annotations, frame]);

  // freehand outline drawing
  useEffect(() => {
    const map = mapRef.current;
    if (!map || mode !== "draw" || !frame) return;
    const draw = new Draw({ type: "Polygon" });
    draw.on("drawend", (event) => {
      handlers.current.onDraw?.(frame.toApi(geometryToJson(event.feature.getGeometry())));
    });
    map.addInteraction(draw);
    return () => map.removeInteraction(draw);
  }, [mode, frame]);

  // labeled area rectangle
  useEffect(() => {
    const map = mapRef.current;
    if (!map || mode !== "area" || !frame) return;
    const draw = new Draw({ type: "Circle", geometryFunction: createBox() });
    draw.on("drawend", (event) => {
      handlers.current.onDrawArea?.(frame.toApi(geometryToJson(event.feature.getGeometry())));
    });
    map.addInteraction(draw);
    return () => map.removeInteraction(draw);
  }, [mode, frame]);

  return <div ref={target} className={`map mode-${mode}`} />;
}
