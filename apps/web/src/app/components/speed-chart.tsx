"use client";

import ReactECharts from "echarts-for-react";

type Point = { timestamp: string; average_speed: number };
export default function SpeedChart({ values }: { values: Point[] }) {
  const option = {
    animationDuration: 350,
    grid: { left: 48, right: 18, top: 18, bottom: 34 },
    tooltip: { trigger: "axis", backgroundColor: "#111a23", borderColor: "#293745", textStyle: { color: "#e8eef4" }, valueFormatter: (value: number) => `${value.toFixed(1)} km/h` },
    xAxis: { type: "category", boundaryGap: false, data: values.map((point) => new Date(point.timestamp).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })), axisLine: { lineStyle: { color: "#293745" } }, axisTick: { show: false }, axisLabel: { color: "#8292a1", fontSize: 10, hideOverlap: true } },
    yAxis: { type: "value", min: 0, axisLabel: { color: "#8292a1", fontSize: 10 }, splitLine: { lineStyle: { color: "#202c37", type: "dashed" } } },
    series: [{ name: "Observed speed", type: "line", smooth: .35, showSymbol: values.length < 15, symbolSize: 5, data: values.map((point) => point.average_speed), lineStyle: { width: 2, color: "#4cdbad" }, itemStyle: { color: "#4cdbad" }, areaStyle: { color: { type: "linear", x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: "rgba(76,219,173,.22)" }, { offset: 1, color: "rgba(76,219,173,0)" }] } } }],
  };
  return <ReactECharts option={option} notMerge lazyUpdate style={{ height: 230, width: "100%" }}/>;
}
