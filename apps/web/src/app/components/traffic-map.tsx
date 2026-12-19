"use client";

import { AttributionControl, LngLatBounds, Map as MapLibreMap, NavigationControl, Popup, setWorkerUrl } from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";

setWorkerUrl("/maplibre-gl-worker.mjs");
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

type Road = { road_id: string; road_name: string; road_type: string; geometry: unknown; start_latitude: number; start_longitude: number; end_latitude: number; end_longitude: number };
type Traffic = { road_id: string; average_speed: number; vehicle_count: number; timestamp: string };
type Place = { lat: string; lon: string; display_name: string };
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
  const [basemap, setBasemap] = useState<"streets" | "satellite">("streets");
  const [searchText, setSearchText] = useState("");
  const [searchResults, setSearchResults] = useState<Place[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchMessage, setSearchMessage] = useState("");
  const [selectedPlace, setSelectedPlace] = useState("");
  const [satelliteAvailable, setSatelliteAvailable] = useState(true);
  const basemapRef = useRef(basemap);
  basemapRef.current = basemap;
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
  const mapRoadGeometry = useMemo(() => {
    const featuresForMap = roads.flatMap((road) => {
      const coords = coordinates(road.geometry, road);
      if (coords.length < 2) return [];
      return [{ type: "Feature" as const, geometry: { type: "LineString" as const, coordinates: coords }, properties: { road_id: road.road_id, road_name: road.road_name } }];
    });
    return { type: "FeatureCollection" as const, features: featuresForMap };
  }, [roads]);

  useEffect(() => {
    if (!container.current || map.current) return;
    const instance = new MapLibreMap({
      container: container.current,
      style: { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#e9edf2" } }] },
      center: [78.146, 11.6643], zoom: 12.5, minZoom: 6, maxZoom: 18, attributionControl: false,
    });
    map.current = instance;
    instance.addControl(new NavigationControl({ showCompass: false }), "top-right");
    instance.addControl(new AttributionControl({ compact: true }), "bottom-right");
    instance.on("load", () => {
      instance.addSource("osm-streets", { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256, maxzoom: 19, attribution: "© <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap contributors</a>" });
      const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080").replace(/\/$/, "");
      instance.addSource("tomtom-satellite", { type: "raster", tiles: [`${apiBase}/api/map/tiles/satellite/{z}/{x}/{y}`], tileSize: 256, minzoom: 6, maxzoom: 18, attribution: "© <a href=\"https://www.tomtom.com\">TomTom</a> · Satellite imagery © Vantor" });
      instance.addSource("tomtom-hybrid", { type: "raster", tiles: [`${apiBase}/api/map/tiles/hybrid/{z}/{x}/{y}`], tileSize: 256, minzoom: 6, maxzoom: 18, attribution: "© <a href=\"https://www.tomtom.com\">TomTom</a>" });
      instance.addLayer({ id: "osm-streets", type: "raster", source: "osm-streets", layout: { visibility: basemapRef.current === "streets" ? "visible" : "none" } });
      instance.addLayer({ id: "tomtom-satellite", type: "raster", source: "tomtom-satellite", layout: { visibility: basemapRef.current === "satellite" ? "visible" : "none" } });
      instance.addLayer({ id: "tomtom-hybrid", type: "raster", source: "tomtom-hybrid", layout: { visibility: basemapRef.current === "satellite" ? "visible" : "none" }, paint: { "raster-opacity": 0.9 } });
      instance.addSource("roads", { type: "geojson", data: mapRoadGeometry });
      instance.addSource("conditions", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      instance.addLayer({ id: "road-casing", type: "line", source: "roads", paint: { "line-color": "#ffffff", "line-width": ["case", ["get", "selected"], 6, 3], "line-opacity": .96 } });
      instance.addLayer({ id: "roads-line", type: "line", source: "roads", paint: { "line-color": "#758391", "line-width": ["case", ["get", "selected"], 2.2, 1.2], "line-opacity": .84 } });
      instance.addLayer({ id: "conditions-line", type: "line", source: "conditions", paint: { "line-color": ["match", ["get", "tone"], "red", "#e24b66", "amber", "#df9a28", "green", "#15a98e", "#83909b"], "line-width": ["case", ["get", "selected"], 4, 2.4], "line-opacity": .97 } });
      instance.addSource("tomtom-flow", { type: "raster", tiles: [`${apiBase}/api/traffic/tiles/flow/{z}/{x}/{y}`], tileSize: 256, minzoom: 6, maxzoom: 16, attribution: "© <a href=\"https://www.tomtom.com\">TomTom</a>" });
      instance.addLayer({ id: "tomtom-flow", type: "raster", source: "tomtom-flow", layout: { visibility: tomtomEnabledRef.current ? "visible" : "none" }, paint: { "raster-opacity": 0.9, "raster-fade-duration": 150 } });
      instance.on("click", "conditions-line", (event) => {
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
      instance.on("mouseenter", "conditions-line", () => { instance.getCanvas().style.cursor = "pointer"; });
      instance.on("mouseleave", "conditions-line", () => { instance.getCanvas().style.cursor = ""; });
    });
    instance.on("error", (event) => {
      const sourceId = (event as typeof event & { sourceId?: string }).sourceId;
      if (sourceId === "tomtom-satellite" || sourceId === "tomtom-hybrid") {
        setSatelliteAvailable(false);
        setSearchMessage("Satellite tiles are unavailable for this TomTom key. Streets view is still available.");
      }
    });
    return () => { instance.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const source = map.current?.getSource("conditions") as GeoJSONSource | undefined;
    if (source) source.setData({ type: "FeatureCollection", features });
  }, [features]);

  useEffect(() => {
    const source = map.current?.getSource("roads") as GeoJSONSource | undefined;
    if (source) source.setData(mapRoadGeometry);
  }, [mapRoadGeometry]);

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

  useEffect(() => {
    const instance = map.current;
    if (!instance?.getLayer("osm-streets")) return;
    instance.setLayoutProperty("osm-streets", "visibility", basemap === "streets" ? "visible" : "none");
    instance.setLayoutProperty("tomtom-satellite", "visibility", basemap === "satellite" ? "visible" : "none");
    instance.setLayoutProperty("tomtom-hybrid", "visibility", basemap === "satellite" ? "visible" : "none");
  }, [basemap]);

  async function searchPlace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (searchText.trim().length < 2) return;
    setSearching(true);
    setSearchMessage("");
    setSearchResults([]);
    try {
      const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080").replace(/\/$/, "");
      const response = await fetch(`${apiBase}/api/locations/search?q=${encodeURIComponent(searchText.trim())}`);
      const payload = await response.json() as { items?: Place[]; error?: string };
      if (!response.ok) throw new Error(payload.error || "Location search failed");
      if (!payload.items?.length) { setSearchMessage("No match in the configured Salem area."); return; }
      setSearchResults(payload.items);
    } catch (error) {
      setSearchMessage(error instanceof Error ? error.message : "Location search failed");
    } finally {
      setSearching(false);
    }
  }

  function selectPlace(place: Place) {
    const latitude = Number(place.lat);
    const longitude = Number(place.lon);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return;
    map.current?.flyTo({ center: [longitude, latitude], zoom: 16, duration: 850 });
    setSelectedPlace(place.display_name);
    setSearchText(place.display_name.split(",")[0]);
    setSearchResults([]);
    setSearchMessage("");
  }

  function fitRoadNetwork() {
    const points = featuresRef.current.flatMap((feature) => feature.geometry.coordinates);
    if (!map.current || points.length === 0) return;
    const bounds = points.reduce((value, point) => value.extend(point as [number, number]), new LngLatBounds(points[0] as [number, number], points[0] as [number, number]));
    map.current.fitBounds(bounds, { padding: 70, maxZoom: 15, duration: 850 });
    setSelectedPlace("");
  }

  return <>
    <div className="traffic-map" ref={container} aria-label="Interactive Salem road map"/>
    <div className="map-tools">
      <form className="map-search" onSubmit={searchPlace}><input value={searchText} onChange={(event) => setSearchText(event.target.value)} placeholder="Find a Salem road or place" aria-label="Find a place in Salem"/><button type="submit" disabled={searching}>{searching ? "…" : "Search"}</button></form>
      {searchResults.length > 0 && <div className="map-search-results">{searchResults.map((place) => <button key={`${place.lat}-${place.lon}`} onClick={() => selectPlace(place)}>{place.display_name}</button>)}</div>}
      <div className="map-tool-row"><div className="map-type-toggle" aria-label="Map style"><button type="button" className={basemap === "streets" ? "selected" : ""} onClick={() => setBasemap("streets")}>Street map</button><button type="button" className={basemap === "satellite" ? "selected" : ""} disabled={!satelliteAvailable} onClick={() => setBasemap("satellite")}>Satellite</button></div><button type="button" className="map-action" onClick={fitRoadNetwork}>Fit Salem roads</button></div>
      <button className={`tomtom-toggle${tomtomEnabled ? " active" : ""}`} onClick={() => setTomtomEnabled((enabled) => !enabled)} aria-pressed={tomtomEnabled}>{tomtomEnabled ? "TomTom live traffic: on" : "TomTom live traffic: off"}</button>
      {(selectedPlace || searchMessage) && <p className="map-search-message">{searchMessage || `Map centered on ${selectedPlace}`}</p>}
    </div>
  </>;
}
