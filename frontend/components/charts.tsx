"use client";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { SERIES_HEX, pct, type Json } from "@/lib/api";

const AXIS = { fontSize: 11, fill: "#666666" };
const GRID = { stroke: "#eef0f3", vertical: false };
const TT = { contentStyle: { fontSize: 12, borderRadius: 6, borderColor: "#e5e7eb" }, cursor: { fill: "rgba(11,61,92,0.06)" } };
export const ASSET_ORDER = ["Equities", "Fixed Income", "Cash", "Real Estate", "Private Equity", "Alternatives", "Commodities", "Other"];

/** One bar per portfolio; colour follows the portfolio's slot (its position in the selection), never its rank. */
export function EntityBars({ data, height = 220, format = pct }: { data: { name: string; value: number | null; slot: number }[]; height?: number; format?: (v: number) => string }) {
  const rows = data.filter((d) => d.value !== null);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={{ top: 20, right: 8, left: 0, bottom: 0 }} barCategoryGap="30%">
        <CartesianGrid {...GRID} />
        <XAxis dataKey="name" tick={AXIS} tickLine={false} axisLine={{ stroke: "#d1d5db" }} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => format(v)} width={56} />
        <ReferenceLine y={0} stroke="#9ca3af" />
        <Tooltip {...TT} formatter={(v) => format(Number(v))} />
        <Bar dataKey="value" radius={[4, 4, 0, 0]} maxBarSize={56}>
          {rows.map((d) => <Cell key={d.name} fill={SERIES_HEX[d.slot]} />)}
          <LabelList dataKey="value" position="top" formatter={(v) => format(Number(v))} style={{ fontSize: 11, fill: "#191919" }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** 100% stacked horizontal bars: one row per portfolio, segments by asset class in fixed order, 2px surface gaps. */
export function AllocationBars({ snaps }: { snaps: Json[] }) {
  const classes = ASSET_ORDER.filter((c) => snaps.some((s) => s.allocation?.[c]));
  const rows = snaps.map((s) => ({ name: s.portfolio.name, ...Object.fromEntries(classes.map((c) => [c, s.allocation?.[c] || 0])) }));
  return (
    <ResponsiveContainer width="100%" height={60 + rows.length * 48}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 4 }} barCategoryGap="28%">
        <XAxis type="number" domain={[0, 1]} tickFormatter={(v) => pct(v, 0)} tick={AXIS} tickLine={false} axisLine={false} />
        <YAxis type="category" dataKey="name" tick={AXIS} width={150} tickLine={false} axisLine={false} />
        <Tooltip {...TT} formatter={(v, n) => [pct(Number(v), 1), n]} />
        <Legend wrapperStyle={{ fontSize: 11 }} iconType="square" />
        {classes.map((c) => (
          <Bar key={c} dataKey={c} stackId="a" fill={SERIES_HEX[ASSET_ORDER.indexOf(c)]} stroke="#ffffff" strokeWidth={2} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Growth of 1 from monthly returns. Each series keeps its slot colour; 2px lines; crosshair tooltip. */
export function GrowthLines({ series, height = 260 }: { series: { name: string; slot: number; points: { date: string; return: number }[]; dashed?: boolean }[]; height?: number }) {
  const dates = Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.date)))).sort();
  const idx: Record<string, Json> = Object.fromEntries(dates.map((d) => [d, { date: d }]));
  for (const s of series) {
    let v = 1;
    for (const p of [...s.points].sort((a, b) => a.date.localeCompare(b.date))) { v *= 1 + p.return; idx[p.date][s.name] = v - 1; }
  }
  const data = dates.map((d) => idx[d]);
  if (!data.length) return <div className="text-sm text-gray-500 py-6 text-center">No monthly return series available</div>;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey="date" tick={AXIS} tickLine={false} axisLine={{ stroke: "#d1d5db" }} tickFormatter={(d) => String(d).slice(0, 7)} minTickGap={24} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => pct(v, 0)} width={48} />
        <ReferenceLine y={0} stroke="#9ca3af" />
        <Tooltip contentStyle={TT.contentStyle} formatter={(v) => pct(Number(v))} cursor={{ stroke: "#9ca3af", strokeWidth: 1 }} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} />}
        {series.map((s) => (
          <Line key={s.name} type="linear" dataKey={s.name} stroke={SERIES_HEX[s.slot]} strokeWidth={2} dot={false}
            strokeDasharray={s.dashed ? "6 4" : undefined} activeDot={{ r: 4, stroke: "#fff", strokeWidth: 2 }} connectNulls />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
