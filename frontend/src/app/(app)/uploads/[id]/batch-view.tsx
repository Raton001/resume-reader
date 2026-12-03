"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, ArrowLeft, FileSpreadsheet, Info, UsersRound } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { BatchFiles, BatchSummary, useBatchStatus } from "@/components/batch-progress";
import { useExport } from "@/components/candidate-dialogs";
import { EmptyState, ErrorState, PageBody, PageHeader, StatusBadge } from "@/components/common";
import { PageSkeleton } from "@/components/page-skeleton";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { errorMessage, get } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { LogEntry, Page } from "@/lib/types";

const LEVEL_ICON = { info: Info, warning: AlertTriangle, error: AlertCircle };
const LEVEL_COLOR = { info: "text-blue-600", warning: "text-amber-600", error: "text-red-600" };

export function BatchDetailView() {
  const { id } = useParams<{ id: string }>();
  const { data: batch, isLoading, error, refetch } = useBatchStatus(id);
  const exp = useExport();
  const [level, setLevel] = useState("all");
  const logs = useQuery({
    queryKey: ["batch-logs", id, level],
    queryFn: () => get<Page<LogEntry>>(`/uploads/${id}/logs`, { level: level === "all" ? undefined : level, page_size: 200 }),
    refetchInterval: batch?.status === "active" ? 4000 : false,
  });

  if (isLoading) return <PageSkeleton />;
  if (error || !batch) return (<><PageHeader title="Upload batch" /><ErrorState message={errorMessage(error)} onRetry={() => refetch()} /></>);

  return (
    <>
      <PageHeader
        title={batch.name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={batch.status} />
            Uploaded {formatDateTime(batch.created_at)}{batch.created_by_name && ` by ${batch.created_by_name}`}
            {batch.archive_filenames.length > 0 && ` · ${batch.archive_filenames.join(", ")}`}
          </span>
        }
        actions={
          <>
            <Button variant="ghost" asChild><Link href="/uploads"><ArrowLeft /> History</Link></Button>
            <Button variant="outline" asChild><Link href={`/candidates?batch_id=${batch.id}`}><UsersRound /> Candidates</Link></Button>
            <Button disabled={exp.isPending || !(batch.counts.completed + batch.counts.needs_review)}
              onClick={() => exp.mutate({ scope: "batch", batch_id: batch.id })}>
              <FileSpreadsheet /> Export batch
            </Button>
          </>
        }
      />
      <PageBody>
        <Card><CardContent><BatchSummary batch={batch} /></CardContent></Card>
        <BatchFiles batch={batch} />
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Processing log</CardTitle>
            <Tabs value={level} onValueChange={setLevel}>
              <TabsList>
                <TabsTrigger value="all" className="text-xs">All</TabsTrigger>
                <TabsTrigger value="warning" className="text-xs">Warnings</TabsTrigger>
                <TabsTrigger value="error" className="text-xs">Errors</TabsTrigger>
              </TabsList>
            </Tabs>
          </CardHeader>
          <CardContent>
            {!logs.data?.items.length ? (
              <EmptyState title="No log entries" />
            ) : (
              <ul className="max-h-[420px] space-y-1 overflow-y-auto">
                {logs.data.items.map((l) => {
                  const Icon = LEVEL_ICON[l.level];
                  return (
                    <li key={l.id} className="flex gap-3 rounded-md px-2 py-1.5 text-sm hover:bg-muted/50">
                      <Icon className={`mt-0.5 size-4 shrink-0 ${LEVEL_COLOR[l.level]}`} />
                      <span className="min-w-0 flex-1 break-words">{l.message}</span>
                      <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{formatDateTime(l.created_at)}</span>
                    </li>
                  );
                })}
              </ul>
            )}
          </CardContent>
        </Card>
      </PageBody>
    </>
  );
}
