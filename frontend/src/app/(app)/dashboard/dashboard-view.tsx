"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Copy, FileStack, Upload, UsersRound, XCircle } from "lucide-react";
import Link from "next/link";

import { ActivityChart } from "./activity-chart";
import { useAuth } from "@/components/auth-provider";
import {
  ConfidenceBadge,
  EmptyState,
  ErrorState,
  PageBody,
  PageHeader,
  StatCard,
  StatusBadge,
} from "@/components/common";
import { PageSkeleton } from "@/components/page-skeleton";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { errorMessage, get } from "@/lib/api";
import { formatNumber, formatRelative } from "@/lib/format";
import type { DashboardStats } from "@/lib/types";

export function DashboardView() {
  const me = useAuth();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => get<DashboardStats>("/dashboard/stats"),
    refetchInterval: (q) => (q.state.data?.pending ? 5000 : 30000),
  });

  const firstName = me.user.full_name.split(" ")[0];
  const header = (
    <PageHeader
      title={`Welcome back, ${firstName}`}
      description="Overview of resume processing across your organization."
      actions={
        <Button asChild>
          <Link href="/upload">
            <Upload /> Upload resumes
          </Link>
        </Button>
      }
    />
  );
  if (isLoading) return (<>{header}<PageSkeleton /></>);
  if (error || !data) return (<>{header}<ErrorState message={errorMessage(error)} onRetry={() => refetch()} /></>);

  return (
    <>
      {header}
      <PageBody>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
          <StatCard label="Total resumes uploaded" value={formatNumber(data.total_resumes)} icon={FileStack}
            hint={data.pending ? `${formatNumber(data.pending)} still processing` : "All processing complete"} />
          <StatCard label="Successfully processed" value={formatNumber(data.processed)} icon={CheckCircle2} tone="success"
            hint={`${data.success_rate}% success rate`} />
          <StatCard label="Failed resumes" value={formatNumber(data.failed)} icon={XCircle} tone="danger" hint="Unreadable or corrupt files" />
          <StatCard label="Candidates extracted" value={formatNumber(data.total_candidates)} icon={UsersRound} tone="info" />
          <StatCard label="Duplicate candidates" value={formatNumber(data.duplicate_candidates)} icon={Copy} tone="warning"
            hint={<Link href="/duplicates" className="hover:underline">Review duplicates →</Link>} />
          <StatCard label="Requiring review" value={formatNumber(data.needs_review)} icon={AlertTriangle} tone="warning"
            hint={<Link href="/candidates?status=needs_review" className="hover:underline">Open review queue →</Link>} />
        </div>

        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Processing activity</CardTitle>
              <CardDescription>Resumes processed per day, last 14 days</CardDescription>
            </CardHeader>
            <CardContent>
              <ActivityChart activity={data.activity} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Processing success rate</CardTitle>
              <CardDescription>Completed or needs-review vs. failed</CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              <p className="text-4xl font-semibold tracking-tight tabular-nums">{data.success_rate}%</p>
              <Progress value={data.success_rate} aria-label="Success rate" />
              <dl className="grid grid-cols-3 gap-2 text-sm">
                <div><dt className="text-muted-foreground">Processed</dt><dd className="font-medium tabular-nums">{formatNumber(data.processed)}</dd></div>
                <div><dt className="text-muted-foreground">Failed</dt><dd className="font-medium tabular-nums">{formatNumber(data.failed)}</dd></div>
                <div><dt className="text-muted-foreground">Pending</dt><dd className="font-medium tabular-nums">{formatNumber(data.pending)}</dd></div>
              </dl>
            </CardContent>
          </Card>
        </div>

        <div className="grid gap-4 xl:grid-cols-5">
          <Card className="xl:col-span-2">
            <CardHeader>
              <CardTitle>Recent uploads</CardTitle>
              <CardAction><Button variant="ghost" size="sm" asChild><Link href="/uploads">View all</Link></Button></CardAction>
            </CardHeader>
            <CardContent className="space-y-4">
              {data.recent_batches.length === 0 ? (
                <EmptyState icon={Upload} title="No uploads yet" description="Upload resumes or a ZIP/RAR archive to get started."
                  action={<Button size="sm" asChild><Link href="/upload">Upload resumes</Link></Button>} />
              ) : (
                data.recent_batches.map((b) => (
                  <Link key={b.id} href={`/uploads/${b.id}`} className="block rounded-lg border p-3 transition-colors hover:bg-muted/50">
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-sm font-medium">{b.name}</p>
                      <StatusBadge status={b.status} />
                    </div>
                    <div className="mt-2 flex items-center gap-3">
                      <Progress value={b.counts.progress} className="h-1.5" />
                      <span className="w-10 text-right text-xs tabular-nums text-muted-foreground">{Math.round(b.counts.progress)}%</span>
                    </div>
                    <p className="mt-1.5 text-xs text-muted-foreground">
                      {formatNumber(b.counts.total)} resumes · {b.counts.failed} failed · {formatRelative(b.created_at)}
                    </p>
                  </Link>
                ))
              )}
            </CardContent>
          </Card>
          <Card className="xl:col-span-3">
            <CardHeader>
              <CardTitle>Recent candidates</CardTitle>
              <CardAction><Button variant="ghost" size="sm" asChild><Link href="/candidates">View all</Link></Button></CardAction>
            </CardHeader>
            <CardContent className="px-0">
              {data.recent_candidates.length === 0 ? (
                <EmptyState icon={UsersRound} title="No candidates yet" description="Candidates appear here as resumes are processed." />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="pl-6">Candidate</TableHead>
                      <TableHead>Contact number</TableHead>
                      <TableHead>Confidence</TableHead>
                      <TableHead className="pr-6">Status</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.recent_candidates.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell className="pl-6">
                          <Link href={`/candidates/${c.id}`} className="font-medium hover:underline">{c.full_name ?? <span className="italic text-muted-foreground">Unknown name</span>}</Link>
                          <p className="text-xs text-muted-foreground">{c.email ?? "No email"}</p>
                        </TableCell>
                        <TableCell className="tabular-nums">{c.phone ?? "—"}</TableCell>
                        <TableCell><ConfidenceBadge value={c.extraction_confidence} /></TableCell>
                        <TableCell className="pr-6"><StatusBadge status={c.status} /></TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </div>
      </PageBody>
    </>
  );
}
