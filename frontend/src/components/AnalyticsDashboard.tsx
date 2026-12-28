"use client";

import { useEffect, useState } from "react";
import { clearAnalytics, fetchAnalytics } from "@/lib/api";
import { BENCH_METRICS, ENGINE_EVALS, VERTICALS } from "@/lib/constants";
import type {
  AnalyticsProviderRow,
  AnalyticsResponse,
  BenchMetricKey,
  ChartMode,
  ProviderInfo,
  VerticalKey,
} from "@/types/omnisearch";
import { ProviderLogo } from "./Logos";

interface AnalyticsDashboardProps {
  providers: ProviderInfo[];
  sharedServer: boolean;
}

interface MergedEngineRow {
  id: string;
  name: string;
  isSoon: boolean;
  live: AnalyticsProviderRow | null;
  benchmark: number | null;
  accuracy: number | null;
  eval_f1: number | null;
  freshness: number | null;
  coverage: number | null;
  cost1k: number | null;
  popularity: string;
  tierKey: "popular" | "great" | "good" | "soon";
  verticals: Partial<Record<VerticalKey, number>>;
}

interface TooltipState {
  row: MergedEngineRow;
  cx: number;
  primaryText: string;
  secondaryText?: string;
}

const tierStroke = (tierKey: MergedEngineRow["tierKey"]) =>
  tierKey === "popular" ? "#10b981" : tierKey === "great" ? "#0ea5e9" : tierKey === "good" ? "#8b5cf6" : "#fbbf24";

export function AnalyticsDashboard({ providers, sharedServer }: AnalyticsDashboardProps) {
  const [days, setDays] = useState("");
  const [chartMode, setChartMode] = useState<ChartMode>("benchmarks");
  const [benchMetric, setBenchMetric] = useState<BenchMetricKey>("benchmark");
  const [vertical, setVertical] = useState<VerticalKey>("general_discovery");
  const [data, setData] = useState<AnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);

  const load = async (period: string) => {
    setLoading(true);
    setError(null);
    try {
      setData(await fetchAnalytics(period));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(days);
  }, [days]);

  const byProv = new Map((data?.providers || []).map((x) => [x.provider, x]));
  const list = providers.length
    ? providers
    : Object.keys(ENGINE_EVALS).map((id) => ({
        id,
        name: id,
        status: id === "xai" || id === "openai" ? "coming_soon" : "available",
      }));

  const rows: MergedEngineRow[] = list.map((p) => {
    const ev = ENGINE_EVALS[p.id] || {
      benchmark: 75,
      accuracy: 75,
      eval_f1: 72,
      freshness: 75,
      coverage: 70,
      cost1k: 5.0,
      popularity: "Good",
      tierKey: "good" as const,
      verticals: {},
    };
    const live = byProv.get(p.id) || null;
    const isSoon = p.status === "coming_soon";
    let liveBonus = 0;
    if (live && live.requests > 0 && live.success_rate != null) {
      liveBonus = Math.round((live.success_rate - 0.85) * 6);
    }
    const benchmark = ev.benchmark == null ? null : Math.max(40, Math.min(99, ev.benchmark + liveBonus));
    return {
      id: p.id,
      name: p.name,
      isSoon,
      live,
      benchmark,
      accuracy: ev.accuracy,
      eval_f1: ev.eval_f1,
      freshness: ev.freshness,
      coverage: ev.coverage,
      cost1k: ev.cost1k,
      popularity: isSoon ? "Coming soon" : ev.popularity,
      tierKey: isSoon ? "soon" : ev.tierKey,
      verticals: ev.verticals || {},
    };
  });

  const activeRows = rows.filter((r) => !r.isSoon && r.benchmark != null).sort((a, b) => (b.benchmark || 0) - (a.benchmark || 0));
  const topPop = activeRows[0];
  const runner = activeRows.find((r) => r.id !== topPop?.id && r.tierKey === "great") || activeRows[1];
  const bestValue = [...activeRows].sort(
    (a, b) => (b.benchmark || 0) / (b.cost1k || 10) - (a.benchmark || 0) / (a.cost1k || 10)
  )[0];

  const handleClear = async () => {
    if (!confirm("Delete all recorded search measurements on this machine?")) return;
    await clearAnalytics();
    await load(days);
  };

  // Determine chart configuration for Benchmarks, Verticals, or Live Telemetry
  const renderLineChart = () => {
    const isTelemetry = chartMode === "telemetry";
    const isVert = chartMode === "verticals";
    const measured = rows.filter((r) => r.live && r.live.requests > 0);

    if (isTelemetry && (!data?.total_requests || !measured.length)) {
      return (
        <div className="empty">
          No live searches recorded yet. Run a search in Search Chat and real-time latency + success rate lines will appear here.
        </div>
      );
    }

    const sortedRows = isTelemetry
      ? measured
      : [...rows].sort((a, b) => {
          const av = a.isSoon ? -1 : isVert ? a.verticals[vertical] || 0 : a[benchMetric] || 0;
          const bv = b.isSoon ? -1 : isVert ? b.verticals[vertical] || 0 : b[benchMetric] || 0;
          return bv - av;
        });

    const primaryVal = (r: MergedEngineRow): number | null => {
      if (isTelemetry) return r.live?.latency_ms.p50 ?? 0;
      if (r.isSoon) return null;
      return isVert ? r.verticals[vertical] ?? null : r[benchMetric];
    };
    const secondaryVal = (r: MergedEngineRow): number | null => {
      if (isTelemetry) return (r.live?.success_rate ?? 1) * 100;
      return r.isSoon ? null : r.accuracy;
    };

    const primaryFmt = (v: number) =>
      isTelemetry ? `${Math.round(v)} ms` : `${Math.round(v)}${benchMetric === "benchmark" || isVert ? "/100" : "%"}`;
    const primaryAxisFmt = (v: number) => (isTelemetry ? `${Math.round(v)}ms` : `${Math.round(v)}`);
    const primarySeriesLabel = isTelemetry
      ? "Median Latency (p50)"
      : isVert
        ? `${VERTICALS[vertical]} Score`
        : BENCH_METRICS[benchMetric].label;
    const secondarySeriesLabel = isTelemetry ? "Success Rate" : "Accuracy";

    const validPrimary = sortedRows.map(primaryVal).filter((v): v is number => v != null);
    const effectiveMax = isTelemetry ? Math.max(...validPrimary, 200) : 100;
    const sortedVals = [...validPrimary].sort((a, b) => a - b);
    const medianVal = sortedVals[Math.floor(sortedVals.length / 2)] || 0;

    const w = 820;
    const hgt = 350;
    const padL = 56;
    const padR = isTelemetry ? 54 : 32;
    const padT = 32;
    const padB = 64;
    const plotW = w - padL - padR;
    const plotH = hgt - padT - padB;
    const step = plotW / Math.max(sortedRows.length, 1);
    const medY = padT + plotH * (1 - Math.min(1, medianVal / effectiveMax));

    const primaryNodes: Array<{ r: MergedEngineRow; cx: number; py: number; bv: number; lv: number | null }> = [];
    const secondaryNodes: Array<{ r: MergedEngineRow; cx: number; py: number; bv: number; lv: number }> = [];

    sortedRows.forEach((r, i) => {
      const cx = padL + step * i + step / 2;
      const bv = primaryVal(r);
      const lv = secondaryVal(r);
      if (bv != null) {
        const py = padT + plotH * (1 - Math.min(1, Math.max(0, bv / effectiveMax)));
        primaryNodes.push({ r, cx, py, bv, lv });
      }
      if (isTelemetry && bv != null && lv != null) {
        const sy = padT + plotH * (1 - Math.min(1, Math.max(0, lv / 100)));
        secondaryNodes.push({ r, cx, py: sy, bv, lv });
      }
    });

    const openTip = (r: MergedEngineRow, cx: number, bv: number | null, lv: number | null) => {
      setTooltip({
        row: r,
        cx,
        primaryText: `${primarySeriesLabel}: ${bv != null ? primaryFmt(bv) : "Coming soon"}`,
        secondaryText: `${secondarySeriesLabel}: ${lv != null ? `${Math.round(lv)}%` : "–"}`,
      });
    };

    return (
      <div className="dual-chart-wrap" onMouseLeave={() => setTooltip(null)}>
        <svg className="dual-chart-svg" viewBox={`0 0 ${w} ${hgt}`}>
          {[0, 1, 2, 3, 4].map((i) => {
            const y = padT + (plotH * i) / 4;
            return (
              <g key={i}>
                <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="rgba(142,155,176,0.16)" />
                <text x={padL - 8} y={y + 4} textAnchor="end" fill={isTelemetry ? "#38bdf8" : "#f472b6"} fontSize="10.5">
                  {primaryAxisFmt(effectiveMax * (1 - i / 4))}
                </text>
                {isTelemetry && (
                  <text x={w - padR + 8} y={y + 4} textAnchor="start" fill="#f472b6" fontSize="10.5">
                    {`${Math.round(100 * (1 - i / 4))}%`}
                  </text>
                )}
              </g>
            );
          })}

          <line x1={padL} y1={medY} x2={w - padR} y2={medY} stroke="#38bdf8" strokeDasharray="5 4" strokeWidth="1.5" />
          <text x={padL + 8} y={Math.max(padT + 12, medY - 6)} fill="#38bdf8" fontSize="11" fontWeight="600">
            {`${isTelemetry ? "Median Latency" : `Median ${primarySeriesLabel}`}: ${primaryFmt(medianVal)}`}
          </text>

          {sortedRows.map((r, i) => {
            const cx = padL + step * i + step / 2;
            const bv = primaryVal(r);
            const lv = secondaryVal(r);
            return (
              <g key={r.id}>
                <line x1={cx} y1={padT} x2={cx} y2={padT + plotH} stroke="rgba(142,155,176,0.08)" />
                <rect
                  x={cx - step / 2}
                  y={padT}
                  width={step}
                  height={plotH}
                  fill="transparent"
                  className="chart-node"
                  onMouseEnter={() => openTip(r, cx, bv, lv)}
                  onClick={() => openTip(r, cx, bv, lv)}
                />
                <rect x={cx - 10} y={hgt - 54} width={20} height={20} rx={5} fill="#ffffff" stroke="rgba(15,23,42,0.18)" />
                <image href={`/logos/${encodeURIComponent(r.id)}.svg`} x={cx - 8} y={hgt - 52} width={16} height={16} />
                <text x={cx} y={hgt - 18} textAnchor="middle" fill="#8e9bb0" fontSize="10">
                  {r.name.split(" ")[0]}
                </text>
                {bv == null && (
                  <g className="chart-node" onMouseEnter={() => openTip(r, cx, null, null)} onClick={() => openTip(r, cx, null, null)}>
                    <circle cx={cx} cy={padT + plotH - 14} r={12} fill="#ffffff" stroke="#fbbf24" strokeWidth="2" strokeDasharray="3 2" />
                    <image href={`/logos/${encodeURIComponent(r.id)}.svg`} x={cx - 8} y={padT + plotH - 22} width={16} height={16} />
                    <text x={cx} y={padT + plotH - 30} textAnchor="middle" fill="#fbbf24" fontSize="9.5" fontWeight="700">
                      Soon
                    </text>
                  </g>
                )}
              </g>
            );
          })}

          {primaryNodes.length > 1 && (
            <>
              <polygon
                points={[
                  `${primaryNodes[0].cx.toFixed(1)},${padT + plotH}`,
                  ...primaryNodes.map((n) => `${n.cx.toFixed(1)},${n.py.toFixed(1)}`),
                  `${primaryNodes[primaryNodes.length - 1].cx.toFixed(1)},${padT + plotH}`,
                ].join(" ")}
                fill={isTelemetry ? "rgba(56,189,248,0.10)" : "rgba(244,114,182,0.10)"}
              />
              <polyline
                points={primaryNodes.map((n) => `${n.cx.toFixed(1)},${n.py.toFixed(1)}`).join(" ")}
                fill="none"
                stroke={isTelemetry ? "#38bdf8" : "#f472b6"}
                strokeWidth="2.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </>
          )}

          {isTelemetry && secondaryNodes.length > 1 && (
            <>
              <polyline
                points={secondaryNodes.map((n) => `${n.cx.toFixed(1)},${n.py.toFixed(1)}`).join(" ")}
                fill="none"
                stroke="#f472b6"
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              {secondaryNodes.map(({ r, cx, py, bv, lv }) => (
                <g key={`${r.id}-sec`} className="chart-node" onMouseEnter={() => openTip(r, cx, bv, lv)} onClick={() => openTip(r, cx, bv, lv)}>
                  <circle cx={cx} cy={py} r={11} fill="#ffffff" stroke="#f472b6" strokeWidth="2.2" />
                  <image href={`/logos/${encodeURIComponent(r.id)}.svg`} x={cx - 7.5} y={py - 7.5} width={15} height={15} />
                </g>
              ))}
            </>
          )}

          {primaryNodes.map(({ r, cx, py, bv, lv }) => (
            <g key={`${r.id}-pri`} className="chart-node" onMouseEnter={() => openTip(r, cx, bv, lv)} onClick={() => openTip(r, cx, bv, lv)}>
              <circle cx={cx} cy={py} r={13} fill="#ffffff" stroke={isTelemetry ? "#38bdf8" : tierStroke(r.tierKey)} strokeWidth="2.5" />
              <image href={`/logos/${encodeURIComponent(r.id)}.svg`} x={cx - 8.5} y={py - 8.5} width={17} height={17} />
              <text x={cx} y={Math.max(padT + 10, py - 17)} textAnchor="middle" fill="#cbd5e1" fontSize="9.5" fontWeight="700">
                {primaryFmt(bv)}
              </text>
            </g>
          ))}
        </svg>

        {tooltip && (
          <div
            className="chart-tooltip"
            style={{ left: `${Math.min(72, Math.max(4, (tooltip.cx / w) * 100))}%`, top: "12px" }}
          >
            <strong>
              <ProviderLogo id={tooltip.row.id} name={tooltip.row.name} />
              <span>{tooltip.row.name}</span>
              <span className={`tier-tag ${tooltip.row.tierKey}`}>{tooltip.row.popularity}</span>
            </strong>
            <div>{tooltip.primaryText}</div>
            {tooltip.secondaryText && <div>{tooltip.secondaryText}</div>}
            {tooltip.row.cost1k != null && <div>{`Cost / 1k: $${tooltip.row.cost1k.toFixed(2)}`}</div>}
            {tooltip.row.live?.requests ? (
              <div>{`Live runs: ${tooltip.row.live.requests} (p50 ${Math.round(tooltip.row.live.latency_ms.p50 || 0)} ms)`}</div>
            ) : null}
          </div>
        )}

        <div className="dual-series-bar">
          {isTelemetry ? (
            <>
              <span className="dual-series-item">
                <span className="swatch-line swatch-line-blue" />
                {primarySeriesLabel}
              </span>
              <span className="dual-series-item">
                <span className="swatch-line" />
                {secondarySeriesLabel}
              </span>
            </>
          ) : (
            <>
              <span className="dual-series-item">
                <span className="swatch-bar swatch-popular" />
                Great &amp; Popular
              </span>
              <span className="dual-series-item">
                <span className="swatch-bar swatch-great" />
                Great
              </span>
              <span className="dual-series-item">
                <span className="swatch-bar swatch-good" />
                Good
              </span>
              <span className="dual-series-item">
                <span className="swatch-bar swatch-soon" />
                Coming soon
              </span>
              <span className="dual-series-item">
                <span className="swatch-line" />
                {`${primarySeriesLabel} line (node icons)`}
              </span>
            </>
          )}
        </div>
      </div>
    );
  };

  const renderScatterPlot = () => {
    const active = rows.filter((r) => !r.isSoon && r.benchmark != null && r.cost1k != null);
    const w = 820;
    const hgt = 360;
    const padL = 56;
    const padR = 46;
    const padT = 28;
    const padB = 52;
    const plotW = w - padL - padR;
    const plotH = hgt - padT - padB;
    const costCounts: Record<string, number> = {};

    return (
      <div className="dual-chart-wrap" onMouseLeave={() => setTooltip(null)}>
        <svg className="dual-chart-svg" viewBox={`0 0 ${w} ${hgt}`}>
          {[100, 90, 80, 70, 60].map((lbl, i) => {
            const y = padT + (plotH * i) / 4;
            return (
              <g key={lbl}>
                <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="rgba(142,155,176,0.16)" strokeDasharray="4 4" />
                <text x={padL - 8} y={y + 4} textAnchor="end" fill="#8e9bb0" fontSize="10.5">
                  {`${lbl}%`}
                </text>
              </g>
            );
          })}
          {[3, 6, 9, 12, 15, 18].map((val, i) => {
            const x = padL + (plotW * i) / 5;
            return (
              <g key={val}>
                <line x1={x} y1={padT} x2={x} y2={padT + plotH} stroke="rgba(142,155,176,0.16)" strokeDasharray="4 4" />
                <text x={x} y={padT + plotH + 20} textAnchor="middle" fill="#8e9bb0" fontSize="10.5">
                  {`$${val}`}
                </text>
              </g>
            );
          })}
          <line x1={padL} y1={padT + plotH} x2={w - padR} y2={padT + plotH} stroke="rgba(142,155,176,0.4)" />
          <line x1={padL} y1={padT} x2={padL} y2={padT + plotH} stroke="rgba(142,155,176,0.4)" />
          <text x={padL + plotW / 2} y={hgt - 8} textAnchor="middle" fill="#8e9bb0" fontSize="10.5" fontWeight="600">
            COST PER 1,000 REQUESTS (USD)
          </text>
          <rect
            x={padL + 6}
            y={padT + 6}
            width={plotW * 0.42}
            height={plotH * 0.36}
            rx={8}
            fill="rgba(16,185,129,0.06)"
            stroke="rgba(16,185,129,0.22)"
            strokeDasharray="4 3"
          />
          <text x={padL + 14} y={padT + 22} fill="#34d399" fontSize="10" fontWeight="700">
            OPTIMAL VALUE ZONE
          </text>

          {active.map((r) => {
            const key = String(r.cost1k);
            const seen = (costCounts[key] = (costCounts[key] || 0) + 1);
            const xJitter = (seen - 1) * 26 - (key === "15" ? 28 : 0);
            const cx = Math.min(
              w - padR - 20,
              Math.max(padL + 20, padL + ((Math.min(18, Math.max(3, r.cost1k || 5)) - 3) / 15) * plotW + xJitter)
            );
            const cy = padT + (1 - (Math.min(100, Math.max(60, r.benchmark || 75)) - 60) / 40) * plotH;
            const showTip = () =>
              setTooltip({
                row: r,
                cx,
                primaryText: `Benchmark: ${r.benchmark}/100`,
                secondaryText: `Accuracy: ${r.accuracy}% · Evals F1: ${r.eval_f1}%`,
              });
            return (
              <g key={r.id} className="chart-node" onMouseEnter={showTip} onClick={showTip}>
                <circle cx={cx} cy={cy} r={14} fill="#ffffff" stroke={tierStroke(r.tierKey)} strokeWidth="2.6" />
                <image href={`/logos/${encodeURIComponent(r.id)}.svg`} x={cx - 9} y={cy - 9} width={18} height={18} />
                <text x={cx + 18} y={cy + 3} fill="#cbd5e1" fontSize="10.5" fontWeight="600">
                  {`${r.name.split(" ")[0]} (${r.benchmark}%)`}
                </text>
              </g>
            );
          })}
        </svg>

        {tooltip && (
          <div
            className="chart-tooltip"
            style={{ left: `${Math.min(72, Math.max(4, (tooltip.cx / w) * 100))}%`, top: "12px" }}
          >
            <strong>
              <ProviderLogo id={tooltip.row.id} name={tooltip.row.name} />
              <span>{tooltip.row.name}</span>
              <span className={`tier-tag ${tooltip.row.tierKey}`}>{tooltip.row.popularity}</span>
            </strong>
            <div>{tooltip.primaryText}</div>
            {tooltip.secondaryText && <div>{tooltip.secondaryText}</div>}
            {tooltip.row.cost1k != null && <div>{`Cost / 1k: $${tooltip.row.cost1k.toFixed(2)}`}</div>}
          </div>
        )}

        <div className="dual-series-bar">
          <span className="dual-series-item">
            <span className="swatch-bar swatch-popular" />
            Great &amp; Popular
          </span>
          <span className="dual-series-item">
            <span className="swatch-bar swatch-great" />
            Great
          </span>
          <span className="dual-series-item">
            <span className="swatch-bar swatch-good" />
            Good
          </span>
        </div>
      </div>
    );
  };

  const chartTitles: Record<ChartMode, { title: string; sub: string }> = {
    benchmarks: {
      title: `${BENCH_METRICS[benchMetric].label} & Accuracy Across Engines`,
      sub: "Hover or click any node icon for full benchmark, accuracy, evals, cost, and live search details.",
    },
    scatter: {
      title: "Quality vs Cost (Benchmark Score % vs Cost / 1k)",
      sub: "Top-left is optimal: higher benchmark accuracy at lower cost per 1,000 requests. Hover or click any engine icon.",
    },
    telemetry: {
      title: "Live Telemetry — Latency (p50) vs Success Rate",
      sub: "Blue line shows measured median latency (ms), pink line shows success rate (%), dashed line marks median.",
    },
    verticals: {
      title: `${VERTICALS[vertical]} — Engine Benchmarks & Accuracy`,
      sub: "Hover or click any node icon for full benchmark, accuracy, evals, cost, and live search details.",
    },
  };

  const num = (v: number | null | undefined, f: (x: number) => string) => (v == null ? "–" : f(v));

  return (
    <section id="analytics-view" className="chat-scroll">
      <div className="chat-container analytics-container">
        <div className="analytics-header">
          <div>
            <h2>Engine Analytics &amp; Benchmarks</h2>
            <p className="analytics-sub">
              Real-time measured telemetry from your searches combined with benchmark, accuracy, evals, and cost comparisons across all engines.
            </p>
          </div>
          <div className="analytics-actions">
            <label className="sr" htmlFor="analytics-period">
              Time period
            </label>
            <select id="analytics-period" value={days} onChange={(e) => setDays(e.target.value)}>
              <option value="">All time</option>
              <option value="1">Last 24 hours</option>
              <option value="7">Last 7 days</option>
              <option value="30">Last 30 days</option>
            </select>
            {!sharedServer && (
              <button type="button" id="analytics-clear" onClick={handleClear}>
                Clear data
              </button>
            )}
          </div>
        </div>

        {/* Highlights */}
        <div id="analytics-highlights" className="highlights-grid">
          {topPop && (
            <div className="highlight-card tier-popular">
              <div className="highlight-tier">Great &amp; Popular · #1 Overall</div>
              <div className="highlight-engine">
                <ProviderLogo id={topPop.id} name={topPop.name} large />
                <strong>{topPop.name}</strong>
              </div>
              <div className="highlight-stat">{`Benchmark ${topPop.benchmark}/100 · Accuracy ${topPop.accuracy}%`}</div>
            </div>
          )}
          {runner && (
            <div className="highlight-card tier-great">
              <div className="highlight-tier">Great · High Precision</div>
              <div className="highlight-engine">
                <ProviderLogo id={runner.id} name={runner.name} large />
                <strong>{runner.name}</strong>
              </div>
              <div className="highlight-stat">{`Benchmark ${runner.benchmark}/100 · Freshness ${runner.freshness}%`}</div>
            </div>
          )}
          {bestValue && (
            <div className="highlight-card tier-good">
              <div className="highlight-tier">Best Quality / Cost</div>
              <div className="highlight-engine">
                <ProviderLogo id={bestValue.id} name={bestValue.name} large />
                <strong>{bestValue.name}</strong>
              </div>
              <div className="highlight-stat">{`Benchmark ${bestValue.benchmark}/100 · $${(bestValue.cost1k || 0).toFixed(2)} / 1k`}</div>
            </div>
          )}
        </div>

        <div className="chart-workspace">
          <div className="chart-nav" role="tablist" aria-label="Analytics chart mode">
            {(
              [
                ["benchmarks", "Benchmarks & Evals", "Accuracy, F1, freshness & popularity tiers"],
                ["scatter", "Quality vs Cost", "Agentic search score vs cost per 1k"],
                ["telemetry", "Live Telemetry", "Dual-axis latency & success rate lines"],
                ["verticals", "Verticals", "Research, Tech, News, Academic & General"],
              ] as Array<[ChartMode, string, string]>
            ).map(([key, title, desc]) => (
              <button
                key={key}
                type="button"
                role="tab"
                className="chart-nav-btn"
                aria-selected={chartMode === key}
                onClick={() => {
                  setTooltip(null);
                  setChartMode(key);
                }}
              >
                <span className="chart-nav-title">{title}</span>
                <span className="chart-nav-desc">{desc}</span>
              </button>
            ))}
          </div>

          <div className="graph-card chart-stage">
            <div className="graph-head">
              <div>
                <h3 id="graph-title">{chartTitles[chartMode].title}</h3>
                <p className="graph-sub" id="graph-sub">
                  {chartTitles[chartMode].sub}
                </p>
              </div>

              <div id="chart-subcontrols" className="metric-tabs" role="tablist" aria-label="Chart sub-metric">
                {chartMode === "benchmarks" &&
                  (Object.keys(BENCH_METRICS) as BenchMetricKey[]).map((k) => (
                    <button
                      key={k}
                      type="button"
                      className="metric-tab"
                      aria-selected={benchMetric === k}
                      onClick={() => setBenchMetric(k)}
                    >
                      {BENCH_METRICS[k].label}
                    </button>
                  ))}
                {chartMode === "verticals" &&
                  (Object.keys(VERTICALS) as VerticalKey[]).map((k) => (
                    <button
                      key={k}
                      type="button"
                      className="metric-tab"
                      aria-selected={vertical === k}
                      onClick={() => setVertical(k)}
                    >
                      {VERTICALS[k]}
                    </button>
                  ))}
              </div>
            </div>

            <div id="chart-legend" className="chart-legend">
              {rows.map((r) => (
                <span key={r.id} className="legend-item">
                  <ProviderLogo id={r.id} name={r.name} />
                  <span>{r.name}</span>
                  {r.isSoon && <span className="tier-tag soon">Soon</span>}
                </span>
              ))}
            </div>

            <div id="analytics-graph" className="analytics-graph">
              {loading ? (
                <div className="loading-pulse">
                  <span className="dot-pulse" />
                  <span>Loading analytics…</span>
                </div>
              ) : error ? (
                <div className="error" role="alert">
                  {`Could not load analytics: ${error}`}
                </div>
              ) : chartMode === "scatter" ? (
                renderScatterPlot()
              ) : (
                renderLineChart()
              )}
            </div>
          </div>
        </div>

        <div className="table-wrap" id="analytics-table-wrap">
          <table>
            <thead>
              <tr>
                {["Engine", "Tier", "Benchmark", "Accuracy", "Searches", "Success", "p50", "p95", "Results/search", "Spend"].map(
                  (col) => (
                    <th key={col}>{col}</th>
                  )
                )}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const p = r.live;
                return (
                  <tr key={r.id}>
                    <td>
                      <div className="td-engine">
                        <ProviderLogo id={r.id} name={r.name} />
                        <span>{r.name}</span>
                      </div>
                    </td>
                    <td>
                      <span className={`tier-tag ${r.tierKey}`}>{r.popularity}</span>
                    </td>
                    <td>{r.benchmark != null ? `${r.benchmark}/100` : "–"}</td>
                    <td>{r.accuracy != null ? `${r.accuracy}%` : "–"}</td>
                    <td>{p ? p.requests : 0}</td>
                    <td>{p ? `${p.success} (${num(p.success_rate, (v) => `${Math.round(v * 100)}%`)})` : "–"}</td>
                    <td>{p ? num(p.latency_ms.p50, (v) => `${Math.round(v)} ms`) : "–"}</td>
                    <td>{p ? num(p.latency_ms.p95, (v) => `${Math.round(v)} ms`) : "–"}</td>
                    <td>{p ? num(p.avg_results, (v) => v.toFixed(1)) : "–"}</td>
                    <td>{p && p.priced_requests ? `$${p.spend_usd.toFixed(4)}` : "–"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
