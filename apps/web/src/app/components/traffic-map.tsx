"use client";

import { AttributionControl, LngLatBounds, Map as MapLibreMap, NavigationControl, Popup, setWorkerUrl } from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";

setWorkerUrl("/maplibre-gl-worker.mjs");
import { useEffect, useMemo, useRef, useState } from "react";

type Road = { road_id: string; road_name: string; road_type: string; geometry: unknown; start_latitude: number; start_longitude: number; end_latitude: number; end_longitude: number };
type Traffic = { road_id: string; average_speed: number; vehicle_count: number; timestamp: string };
type Props = { roads: Road[]; traffic: Map<string, Traffic>; selectedRoadId?: string; onSelect: (id: string) => void };
type Feature = GeoJSON.Feature<GeoJSON.LineString, { road_id: string; road_name: string; speed: number | null; vehicles: number | null; tone: string; selected: boolean }>;

function coordinates(value: unknown, road: Road): [number, number][] {
  let points: unknown = value;
  if (typeof points === "string") {
    const raw = points;
    try { points = JSON.parse(raw); } catch { points = raw.split(";").map((pair) => pair.trim().split(/[\s,]+/).map(Number)); }
  }
  if (points && typeof points === "object" && "coordinates" in points) points = (points as { coordinates: unknown }).coordinates;
  if (!Array.isArray(points)) return [[road.start_longitude, road.start_latitude], [road.end_longitude, road.end_latitude]];
  const result: [number, number][] = [];
  for (const point of points) {
    let pair: unknown = point;
    if (typeof pair === "string") pair = pair.trim().split(/[\s,]+/).map(Number);
    if (Array.isArray(pair) && pair.length >= 2) {
      const first = Number(pair[0]); const second = Number(pair[1]);
      if (Number.isFinite(first) && Number.isFinite(second) && Math.abs(first) <= 180 && Math.abs(second) <= 90) result.push([first, second]);
    }
  }
  return result.length >= 2 ? result : [[road.start_longitude, road.start_latitude], [road.end_longitude, road.end_latitude]];
}
function congestion(speed: number | undefined) { return speed == null ? "unknown" : speed < 25 ? "red" : speed < 40 ? "amber" : "green"; }

export default function TrafficMap({ roads, traffic, selectedRoadId, onSelect }: Props) {
  const [tomtomEnabled, setTomtomEnabled] = useState(false);
  const tomtomEnabledRef = useRef(tomtomEnabled);
  tomtomEnabledRef.current = tomtomEnabled;
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const featuresRef = useRef<Feature[]>([]);
  const selectRef = useRef(onSelect);
  selectRef.current = onSelect;
  const features = useMemo<Feature[]>(() => roads.flatMap((road) => {
    const observation = traffic.get(road.road_id);
    const coords = coordinates(road.geometry, road);
    if (coords.length < 2) return [];
    return [{ type: "Feature", geometry: { type: "LineString", coordinates: coords }, properties: { road_id: road.road_id, road_name: road.road_name, speed: observation?.average_speed ?? null, vehicles: observation?.vehicle_count ?? null, tone: congestion(observation?.average_speed), selected: road.road_id === selectedRoadId } }];
  }), [roads, traffic, selectedRoadId]);
  featuresRef.current = features;

  useEffect(() => {
    if (!container.current || map.current) return;
    const instance = new MapLibreMap({
      container: container.current,
      style: { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#0b121a" } }] },
      center: [78.146, 11.6643], zoom: 12.5, attributionControl: false,
    });
    map.current = instance;
    instance.addControl(new NavigationControl({ showCompass: false }), "top-right");
    instance.addControl(new AttributionControl({ compact: true }), "bottom-right");
    instance.on("load", () => {
      instance.addSource("roads", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      (instance.getSource("roads") as GeoJSONSource).setData({ type: "FeatureCollection", features: featuresRef.current });
      instance.addLayer({ id: "road-casing", type: "line", source: "roads", paint: { "line-color": "#071018", "line-width": ["case", ["get", "selected"], 7, 4], "line-opacity": .92 } });
      instance.addLayer({ id: "roads-line", type: "line", source: "roads", paint: { "line-color": ["match", ["get", "tone"], "red", "#ff6475", "amber", "#ffbd66", "green", "#4cdbad", "#657789"], "line-width": ["case", ["get", "selected"], 4, 2], "line-opacity": .95 } });
      const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080").replace(/\/$/, "");
      instance.addSource("tomtom-flow", { type: "raster", tiles: [`${apiBase}/api/traffic/tiles/flow/{z}/{x}/{y}`], tileSize: 256, minzoom: 6, maxzoom: 16, attribution: "© <a href=\"https://www.tomtom.com\">TomTom</a>" });
      instance.addLayer({ id: "tomtom-flow", type: "raster", source: "tomtom-flow", layout: { visibility: tomtomEnabledRef.current ? "visible" : "none" }, paint: { "raster-opacity": 0.9, "raster-fade-duration": 150 } });
      instance.on("click", "roads-line", (event) => {
        const feature = event.features?.[0];
        const id = feature?.properties?.road_id as string | undefined;
        if (id) selectRef.current(id);
        if (feature?.geometry.type === "LineString") {
          const props = feature.properties ?? {};
          const content = document.createElement("div");
          const name = document.createElement("strong");
          const detail = document.createElement("div");
          name.textContent = String(props.road_name ?? "Road");
          detail.textContent = props.speed == null ? "No recent observation" : `${Number(props.speed).toFixed(1)} km/h observed`;
          content.append(name, detail);
          new Popup({ closeButton: false, offset: 10 }).setLngLat(event.lngLat).setDOMContent(content).addTo(instance);
        }
      });
      instance.on("mouseenter", "roads-line", () => { instance.getCanvas().style.cursor = "pointer"; });
      instance.on("mouseleave", "roads-line", () => { instance.getCanvas().style.cursor = ""; });
    });
    return () => { instance.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const source = map.current?.getSource("roads") as GeoJSONSource | undefined;
    if (source) source.setData({ type: "FeatureCollection", features });
  }, [features]);

  useEffect(() => {
    if (!roads.length || !map.current) return;
    const points = features.flatMap((feature) => feature.geometry.coordinates);
    if (points.length) {
      const bounds = points.reduce((value, point) => value.extend(point as [number, number]), new LngLatBounds(points[0] as [number, number], points[0] as [number, number]));
      map.current.fitBounds(bounds, { padding: 48, maxZoom: 14, duration: 500 });
    }
  // Fit once when road geometry arrives; observation updates should not keep moving the user's map.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roads]);

  useEffect(() => {
    const layer = map.current?.getLayer("tomtom-flow");
    if (layer) map.current?.setLayoutProperty("tomtom-flow", "visibility", tomtomEnabled ? "visible" : "none");
  }, [tomtomEnabled]);

  return <><div className="traffic-map" ref={container} aria-label="Interactive Salem road map"/><button className={`tomtom-toggle${tomtomEnabled ? " active" : ""}`} onClick={() => setTomtomEnabled((enabled) => !enabled)} aria-pressed={tomtomEnabled}>{tomtomEnabled ? "TomTom flow: on" : "TomTom flow: off"}</button></>;
}
