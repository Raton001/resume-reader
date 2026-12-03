"use client";

import { AlertTriangle, CheckCircle2, Table2, XCircle } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";

import { Button } from "@/components/ui/button";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { DashboardStats } from "@/lib/types";

// Status palette (fixed roles: good / warning / critical). Amber is sub-3:1 by design, so every
// series is paired with an icon + text label in the legend, and a table view is available.
const config = {
  completed: { label: "Completed", color: "#0aac23", icon: CheckCircle2 },
  needs_review: { label: "Needs review", color: "#fbb315", icon: AlertTriangle },
  failed: { label: "Failed", color: "#dc3c3d", icon: XCircle },
} satisfies ChartConfig;

const shortDate = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

export function ActivityChart({ activity }: { activity: DashboardStats["activity"] }) {
  const [asTable, setAsTable] = useState(false);
  const data = activity.map((d) => ({
    date: d.date,
    completed: d.processed - d.needs_review,
    needs_review: d.needs_review,
    failed: d.failed,
  }));
  const keys = ["completed", "needs_review", "failed"] as const;

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <ul className="flex flex-wrap items-center gap-4 text-xs text-muted-foreground" aria-label="Legend">
          {keys.map((k) => {
            const Icon = config[k].icon;
            return (
              <li key={k} className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-[3px]" style={{ background: config[k].color }} />
                <Icon className="size-3.5" aria-hidden />
                {config[k].label}
              </li>
            );
          })}
        </ul>
        <Button variant="ghost" size="xs" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          <Table2 /> {asTable ? "Show chart" : "View as table"}
        </Button>
      </div>
      {asTable ? (
        <div className="max-h-[260px] overflow-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Date</TableHead>
                <TableHead className="text-right">Completed</TableHead>
                <TableHead className="text-right">Needs review</TableHead>
                <TableHead className="text-right">Failed</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.map((d) => (
                <TableRow key={d.date}>
                  <TableCell>{shortDate(d.date)}</TableCell>
                  <TableCell className="text-right tabular-nums">{d.completed}</TableCell>
                  <TableCell className="text-right tabular-nums">{d.needs_review}</TableCell>
                  <TableCell className="text-right tabular-nums">{d.failed}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : (
        <ChartContainer config={config} className="h-[260px] w-full">
          <BarChart data={data} margin={{ left: -12, right: 4, top: 8 }} barCategoryGap="28%">
            <CartesianGrid vertical={false} stroke="#e7e7e7" />
            <XAxis dataKey="date" tickLine={false} axisLine={{ stroke: "#c2c2c2" }} tickMargin={8}
              tickFormatter={shortDate} minTickGap={16} fontSize={11} />
            <YAxis tickLine={false} axisLine={false} allowDecimals={false} width={44} fontSize={11} />
            <ChartTooltip cursor={{ fill: "var(--muted)" }} content={<ChartTooltipContent labelFormatter={(v) => shortDate(String(v))} />} />
            {keys.map((k, i) => (
              <Bar key={k} dataKey={k} stackId="a" fill={`var(--color-${k})`}
                stroke="var(--card)" strokeWidth={2}
                radius={i === keys.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]} maxBarSize={28} />
            ))}
          </BarChart>
        </ChartContainer>
      )}
    </div>
  );
}
