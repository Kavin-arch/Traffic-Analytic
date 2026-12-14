const modules = ["Live traffic", "Analytics", "Predictions", "Traffic flow", "Monitoring", "Alerts"];

export default async function Home() {
  const apiBase = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8080";
  let apiStatus = "unavailable";
  try {
    const response = await fetch(`${apiBase}/api/health`, { cache: "no-store", signal: AbortSignal.timeout(1500) });
    if (response.ok) apiStatus = "online";
  } catch {
    // The shell remains available while dependent services are starting.
  }

  return (
    <main className="min-h-screen bg-canvas text-slate-100">
      <header className="flex items-center justify-between border-b border-line px-8 py-5">
        <div className="flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-accent/10 text-accent">↗</div>
          <div><p className="text-sm font-semibold tracking-wide">CITY TRAFFIC</p><p className="text-xs text-muted">Operations center</p></div>
        </div>
        <div className="flex items-center gap-2 rounded-full border border-line px-3 py-1.5 text-xs text-muted">
          <span className={`h-2 w-2 rounded-full ${apiStatus === "online" ? "bg-accent" : "bg-amber-400"}`} />
          API {apiStatus}
        </div>
      </header>

      <div className="mx-auto max-w-[1440px] px-8 py-8">
        <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div><p className="mb-2 text-xs uppercase tracking-[0.2em] text-accent">Traffic intelligence</p><h1 className="text-3xl font-semibold tracking-tight">Live operations</h1><p className="mt-2 text-sm text-muted">Regional traffic monitoring and congestion outlook</p></div>
          <div className="rounded-lg border border-line bg-panel px-4 py-2 text-sm text-muted">Region <span className="ml-2 font-medium text-slate-200">Salem, India</span></div>
        </div>

        <nav aria-label="Dashboard modules" className="mb-6 flex flex-wrap gap-2">
          {modules.map((module, index) => <span key={module} className={`rounded-lg border px-3 py-2 text-sm ${index === 0 ? "border-accent/40 bg-accent/10 text-accent" : "border-line bg-panel text-muted"}`}>{module}</span>)}
        </nav>

        <section className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-h-[480px] overflow-hidden rounded-xl border border-line bg-panel">
            <div className="flex items-center justify-between border-b border-line px-5 py-4">
              <div><h2 className="text-sm font-semibold">Road network</h2><p className="mt-1 text-xs text-muted">Live segment conditions will appear when the simulator and stream pipeline are enabled.</p></div>
              <span className="rounded-md border border-line px-2.5 py-1 text-xs text-muted">Map view</span>
            </div>
            <div className="grid min-h-[390px] place-items-center bg-[radial-gradient(ellipse_at_center,_rgba(37,56,72,0.35),_rgba(10,15,24,0.8)_70%)] px-6 text-center">
              <div className="max-w-sm"><div className="mx-auto mb-4 grid h-12 w-12 place-items-center rounded-full border border-line bg-[#0b111a] text-xl text-muted">⌖</div><p className="font-medium">No traffic events yet</p><p className="mt-2 text-sm leading-6 text-muted">The map will populate from validated road events. No sample metrics are shown as live data.</p></div>
            </div>
          </div>
          <aside className="space-y-5">
            <section className="rounded-xl border border-line bg-panel p-5"><div className="flex items-center justify-between"><h2 className="text-sm font-semibold">Network snapshot</h2><span className="text-xs text-muted">Awaiting data</span></div><div className="mt-5 divide-y divide-line">{["Average speed", "Vehicles observed", "Congested roads"].map(item => <div key={item} className="flex items-center justify-between py-4 text-sm"><span className="text-muted">{item}</span><span className="text-xs text-slate-500">No data</span></div>)}</div></section>
            <section className="rounded-xl border border-line bg-panel p-5"><div className="flex items-center justify-between"><h2 className="text-sm font-semibold">Recent alerts</h2><span className="text-xs text-muted">0 active</span></div><div className="mt-4 rounded-lg border border-dashed border-line px-4 py-6 text-center text-sm text-muted">No alerts received</div></section>
          </aside>
        </section>
        <footer className="mt-6 flex flex-wrap justify-between gap-2 text-xs text-muted"><span>Data pipeline status: not configured in Phase 1</span><span>Gateway: {apiStatus}</span></footer>
      </div>
    </main>
  );
}
