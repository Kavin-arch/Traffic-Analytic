"use client";

import { motion } from "framer-motion";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import { useDashboardStore } from "../store";

const TrafficMap = dynamic(() => import("./traffic-map"), { ssr: false, loading: () => <div className="map-loading">Loading road network…</div> });
const SpeedChart = dynamic(() => import("./speed-chart"), { ssr: false, loading: () => <div className="chart-empty">Loading chart…</div> });

const API = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080").replace(/\/$/, "");
type Envelope<T> = { items: T[]; count: number };
type Road = { road_id: string; road_name: string; road_type: string; city: string; geometry: unknown; start_latitude: number; start_longitude: number; end_latitude: number; end_longitude: number; free_flow_speed: number | null };
type Traffic = { event_id: string; road_id: string; road_name: string; timestamp: string; vehicle_count: number; average_speed: number; traffic_density: number | null; source: string };
type Alert = { alert_id: string; road_id: string; alert_type: string; severity: string; message: string; created_at: string; status: string };
type Prediction = { prediction_id: string; road_id: string; forecast_timestamp: string; predicted_speed: number; predicted_vehicle_count: number; predicted_congestion_level: string; model_version: string };

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`${API}${path}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`Gateway returned ${response.status}`);
  return response.json() as Promise<T>;
}
const number = (value: number | null | undefined, digits = 0) => value == null || !Number.isFinite(value) ? "—" : value.toFixed(digits);
const timeAgo = (value: string | undefined, ready: boolean) => {
  if (!ready) return "—";
  if (!value) return "No observations";
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 1000));
  return seconds < 60 ? `${seconds}s ago` : seconds < 3600 ? `${Math.floor(seconds / 60)}m ago` : `${Math.floor(seconds / 3600)}h ago`;
};
const tone = (level?: string) => level?.toLowerCase() === "red" || level?.toLowerCase() === "high" || level?.toLowerCase() === "critical" ? "red" : level?.toLowerCase() === "yellow" || level?.toLowerCase() === "medium" || level?.toLowerCase() === "warning" ? "amber" : "green";

export default function Dashboard() {
  const queryClient = useQueryClient();
  const selectedRoadId = useDashboardStore((state) => state.selectedRoadId);
  const setSelectedRoadId = useDashboardStore((state) => state.setSelectedRoadId);
  const [stream, setStream] = useState("connecting");
  const [hydrated, setHydrated] = useState(false);
  const [clock, setClock] = useState("--:--");
  const roads = useQuery({ queryKey: ["roads"], queryFn: () => get<Envelope<Road>>("/api/roads?limit=500"), refetchInterval: 60_000 });
  const traffic = useQuery({ queryKey: ["traffic"], queryFn: () => get<Envelope<Traffic>>("/api/traffic/latest?limit=500"), refetchInterval: 15_000 });
  const alerts = useQuery({ queryKey: ["alerts"], queryFn: () => get<Envelope<Alert>>("/api/alerts?status=open&limit=10"), refetchInterval: 20_000 });
  const predictions = useQuery({ queryKey: ["predictions"], queryFn: () => get<Envelope<Prediction>>("/api/predictions?limit=10"), refetchInterval: 30_000 });

  useEffect(() => {
    setHydrated(true);
    const updateClock = () => setClock(new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }));
    updateClock();
    const timer = setInterval(updateClock, 30_000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    let socket: WebSocket | undefined;
    let retry: ReturnType<typeof setTimeout>;
    let stopped = false;
    const connect = () => {
      if (stopped) return;
      const url = API.replace(/^http/, "ws") + "/api/ws";
      socket = new WebSocket(url);
      socket.onopen = () => setStream("connected");
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as { topic?: string };
          if (message.topic === "traffic.processed") void queryClient.invalidateQueries({ queryKey: ["traffic"] });
          if (message.topic === "traffic.alerts") void queryClient.invalidateQueries({ queryKey: ["alerts"] });
          if (message.topic === "traffic.predictions") void queryClient.invalidateQueries({ queryKey: ["predictions"] });
        } catch { /* Ignore malformed stream frames and keep polling fallback. */ }
      };
      socket.onerror = () => socket?.close();
      socket.onclose = () => { setStream("polling"); if (!stopped) retry = setTimeout(connect, 8_000); };
    };
    connect();
    return () => { stopped = true; clearTimeout(retry); socket?.close(); };
  }, [queryClient]);

  const roadItems = roads.data?.items ?? [];
  const trafficItems = traffic.data?.items ?? [];
  const alertItems = alerts.data?.items ?? [];
  const predictionItems = predictions.data?.items ?? [];
  const selectedRoad = roadItems.find((road) => road.road_id === selectedRoadId) ?? roadItems[0];
  useEffect(() => { if (!selectedRoadId && roadItems[0]) setSelectedRoadId(roadItems[0].road_id); }, [selectedRoadId, roadItems, setSelectedRoadId]);
  const trafficByRoad = useMemo(() => new Map(trafficItems.map((item) => [item.road_id, item])), [trafficItems]);
  const averageSpeed = trafficItems.length ? trafficItems.reduce((sum, item) => sum + item.average_speed, 0) / trafficItems.length : null;
  const vehicleTotal = trafficItems.length ? trafficItems.reduce((sum, item) => sum + item.vehicle_count, 0) : null;
  const congested = trafficItems.filter((item) => item.average_speed < 25).length;
  const latest = trafficItems.reduce<string | undefined>((value, item) => !value || item.timestamp > value ? item.timestamp : value, undefined);
  const history = useQuery({ queryKey: ["history", selectedRoad?.road_id], enabled: !!selectedRoad?.road_id, queryFn: () => get<Envelope<Traffic>>(`/api/traffic/history?road_id=${encodeURIComponent(selectedRoad!.road_id)}&limit=60`), refetchInterval: 30_000 });
  const loading = roads.isLoading || traffic.isLoading;
  const gatewayDown = roads.isError && traffic.isError;

  return <main className="dashboard-shell">
    <header className="topbar"><a className="brand" href="#top"><span className="brand-mark">↗</span><span><b>FLOWSTATE</b><small>TRAFFIC OPERATIONS</small></span></a><div className="topbar-right"><span className="region-pill"><i className="pin-dot"/> Salem, Tamil Nadu</span><span className="connection"><i className={`status-dot ${stream === "connected" ? "online" : ""}`}/>{stream === "connected" ? "LIVE STREAM" : "POLLING"}</span><time>{clock} IST</time></div></header>
    <div className="dashboard-content" id="top">
      <div className="page-heading"><div><p className="eyebrow">CITY INTELLIGENCE / OVERVIEW</p><h1>Traffic command center</h1><p className="subheading">A live view of the Salem road network and near-term conditions.</p></div><div className="updated"><span className="status-dot online"/> Updated {timeAgo(latest, hydrated)}<button onClick={() => void queryClient.invalidateQueries()}>↻ <span className="sr-only">Refresh data</span></button></div></div>
      {gatewayDown && <div className="error-banner">Can’t reach the API gateway at <code>{API}</code>. Start the gateway and check that this address is reachable from your browser.</div>}
      <section className="metrics-grid" aria-label="Network metrics">
        <Metric label="AVG. OBSERVED SPEED" value={averageSpeed == null ? "—" : `${number(averageSpeed, 1)}`} unit={averageSpeed == null ? "" : "km/h"} foot={trafficItems.length ? `Across ${trafficItems.length} roads with observations` : "Waiting for traffic events"} icon="↗" loading={loading}/>
        <Metric label="VEHICLES OBSERVED" value={vehicleTotal == null ? "—" : number(vehicleTotal)} foot={trafficItems.length ? "Latest count per observed road" : "No traffic events received"} icon="▤" loading={loading}/>
        <Metric label="SLOW ROADS" value={trafficItems.length ? String(congested) : "—"} foot="Observed speed below 25 km/h" icon="⌁" loading={loading}/>
        <Metric label="OPEN ALERTS" value={alerts.isLoading ? "—" : String(alerts.data?.count ?? 0)} foot={alerts.isError ? "Alert feed unavailable" : "Requiring operator attention"} icon="◉" loading={alerts.isLoading}/>
      </section>
      <section className="main-grid">
        <article className="panel map-panel"><div className="panel-heading"><div><div className="title-line"><h2>Road conditions</h2><span className="live-tag"><i/> CURRENT</span></div><p>OSM road geometry with latest observed traffic by segment.</p></div><div className="map-legend"><span><i className="legend-green"/> Moving</span><span><i className="legend-amber"/> Slowing</span><span><i className="legend-red"/> Congested</span></div></div>
          <div className="map-wrap"><TrafficMap roads={roadItems} traffic={trafficByRoad} selectedRoadId={selectedRoad?.road_id} onSelect={setSelectedRoadId}/><div className="map-credit">Road geometry: OpenStreetMap · Conditions from observed events</div></div>
          <div className="map-summary"><span>{roads.data?.count ?? 0} mapped segments</span><span>{trafficItems.length} with traffic observations</span><span className="source-note">Traffic source is simulated</span></div>
        </article>
        <aside className="side-column">
          <article className="panel selected-panel"><div className="panel-heading compact"><div><p className="eyebrow">SELECTED ROAD</p><h2>{selectedRoad?.road_name ?? (roads.isLoading ? "Loading roads…" : "No road selected")}</h2></div><span className="road-type">{selectedRoad?.road_type ?? "—"}</span></div>
            {selectedRoad && <><p className="road-id">{selectedRoad.road_id}</p><div className="road-reading"><strong>{number(trafficByRoad.get(selectedRoad.road_id)?.average_speed, 1)}<small> km/h</small></strong><span className={`condition-chip ${tone(predictionItems.find(p => p.road_id === selectedRoad.road_id)?.predicted_congestion_level)}`}>{trafficByRoad.has(selectedRoad.road_id) ? "Observed" : "No recent event"}</span></div><div className="road-detail"><span>Vehicles observed</span><b>{number(trafficByRoad.get(selectedRoad.road_id)?.vehicle_count)}</b></div><div className="road-detail"><span>Last observation</span><b>{timeAgo(trafficByRoad.get(selectedRoad.road_id)?.timestamp, hydrated)}</b></div></>}
          </article>
          <article className="panel prediction-panel"><div className="section-title"><div><p className="eyebrow">MODEL OUTLOOK</p><h2>Near-term predictions</h2></div><span className="model-mark">ML</span></div>
            {predictionItems.length ? <div className="prediction-list">{predictionItems.slice(0, 4).map((prediction) => <div className="prediction-row" key={prediction.prediction_id}><span className={`condition-dot ${tone(prediction.predicted_congestion_level)}`}/><div className="prediction-road"><b>{roadItems.find(r => r.road_id === prediction.road_id)?.road_name ?? prediction.road_id}</b><small>{hydrated ? new Date(prediction.forecast_timestamp).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) : "—"} forecast</small></div><strong>{number(prediction.predicted_speed, 0)}<small> km/h</small></strong></div>)}</div> : <EmptyState message={predictions.isLoading ? "Loading forecasts…" : "No forecasts available yet"}/>}<p className="model-version">{predictionItems[0]?.model_version ?? "Forecasts appear after the ML pipeline runs"}</p>
          </article>
        </aside>
      </section>
      <section className="lower-grid"><article className="panel chart-panel"><div className="panel-heading"><div><p className="eyebrow">OBSERVATION HISTORY</p><h2>Speed trend <span className="muted-heading">/ {selectedRoad?.road_name ?? "Select a road"}</span></h2></div><span className="chart-unit">KM/H</span></div>{history.data?.items?.length ? <SpeedChart values={[...history.data.items].reverse()}/> : <EmptyState message={history.isLoading ? "Loading observations…" : history.isError ? "History is unavailable" : "No history for this road yet"}/>}</article>
        <article className="panel alerts-panel"><div className="panel-heading"><div><p className="eyebrow">OPERATIONS FEED</p><h2>Open alerts</h2></div><span className="alert-count">{alerts.data?.count ?? 0}</span></div>{alertItems.length ? <div className="alert-list">{alertItems.slice(0, 4).map((alert) => <div className="alert-row" key={alert.alert_id}><span className={`alert-symbol ${tone(alert.severity)}`}>!</span><div><b>{alert.alert_type.replaceAll("_", " ")}</b><p>{alert.message}</p><small>{alert.road_id} · {timeAgo(alert.created_at, hydrated)}</small></div></div>)}</div> : <EmptyState message={alerts.isError ? "Alert feed is unavailable" : "No open alerts"}/>}</article>
      </section>
      <footer className="footer"><span>FLOWSTATE <i/> Salem traffic analytics</span><span>Road data © OpenStreetMap contributors · Event data is simulator generated</span><span>Gateway {gatewayDown ? "unavailable" : "connected"}</span></footer>
    </div>
  </main>;
}

function Metric({ label, value, unit, foot, icon, loading }: { label: string; value: string; unit?: string; foot: string; icon: string; loading: boolean }) {
  return <motion.article className="panel metric-card" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .3 }}><div className="metric-top"><span>{label}</span><i>{icon}</i></div><div className="metric-value">{loading && value === "—" ? <span className="skeleton-value"/> : value}<small>{unit}</small></div><p>{foot}</p></motion.article>;
}
function EmptyState({ message }: { message: string }) { return <div className="empty-state"><span>◌</span><p>{message}</p></div>; }
