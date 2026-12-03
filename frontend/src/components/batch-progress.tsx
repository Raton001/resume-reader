"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, FileArchive, Loader2, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog, EmptyState, FileTypeBadge, Pagination, StatusBadge } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { errorMessage, get, post } from "@/lib/api";
import { formatBytes, formatNumber } from "@/lib/format";
import type { Batch, FileStatus, Page, UploadedFile } from "@/lib/types";

export function useBatchStatus(batchId: string) {
  return useQuery({
    queryKey: ["batch", batchId],
    queryFn: () => get<Batch>(`/uploads/${batchId}/status`),
    refetchInterval: (q) => (q.state.data?.status === "active" ? 2000 : false),
  });
}

const COUNT_TILES: { key: keyof Batch["counts"]; label: string; className: string }[] = [
  { key: "total", label: "Resumes detected", className: "text-foreground" },
  { key: "pending", label: "Pending", className: "text-blue-700" },
  { key: "completed", label: "Completed", className: "text-emerald-700" },
  { key: "needs_review", label: "Needs review", className: "text-amber-700" },
  { key: "failed", label: "Failed", className: "text-red-700" },
];

export function BatchSummary({ batch }: { batch: Batch }) {
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const c = batch.counts;
  const active = batch.status === "active";

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex-1 space-y-2">
          <div className="flex items-center justify-between text-sm">
            <span className="flex items-center gap-2 font-medium">
              {active && <Loader2 className="size-4 animate-spin text-primary" />}
              {active
                ? c.archives_pending
                  ? `Extracting ${c.archives_pending} archive(s)…`
                  : `Processing ${formatNumber(c.pending)} remaining…`
                : batch.status === "cancelled"
                  ? "Processing cancelled"
                  : "Processing complete"}
            </span>
            <span className="tabular-nums text-muted-foreground">{Math.round(c.progress)}%</span>
          </div>
          <Progress value={c.progress} aria-label="Batch progress" />
        </div>
        {active && (
          <Button variant="outline" size="sm" onClick={() => setConfirm(true)}>
            <Ban /> Cancel pending
          </Button>
        )}
      </div>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        {COUNT_TILES.map((t) => (
          <div key={t.key} className="rounded-lg border bg-muted/30 px-3 py-2.5">
            <dt className="text-xs text-muted-foreground">{t.label}</dt>
            <dd className={`text-lg font-semibold tabular-nums ${t.className}`}>{formatNumber(c[t.key] as number)}</dd>
          </div>
        ))}
      </dl>
      {(batch.ignored_files_count > 0 || c.cancelled > 0) && (
        <p className="text-xs text-muted-foreground">
          {batch.ignored_files_count > 0 && `${batch.ignored_files_count} unsupported or unsafe archive entries were ignored (see logs). `}
          {c.cancelled > 0 && `${c.cancelled} file(s) cancelled.`}
        </p>
      )}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Cancel pending processing?"
        description="Files that have not started processing will be cancelled. Files already being processed will finish. You can retry cancelled files later."
        confirmLabel="Cancel pending files"
        destructive
        onConfirm={async () => {
          try {
            await post(`/uploads/${batch.id}/cancel`);
            toast.success("Pending files cancelled");
            await queryClient.invalidateQueries({ queryKey: ["batch", batch.id] });
            await queryClient.invalidateQueries({ queryKey: ["batch-files", batch.id] });
          } catch (e) {
            toast.error(errorMessage(e));
          }
        }}
      />
    </div>
  );
}

const FILTERS: { value: string; label: string }[] = [
  { value: "all", label: "All" },
  { value: "processing", label: "Processing" },
  { value: "completed", label: "Completed" },
  { value: "needs_review", label: "Needs review" },
  { value: "failed", label: "Failed" },
];

export function BatchFiles({ batch }: { batch: Batch }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);
  const pageSize = 50;
  // Include the batch's progress in the key so the list refetches on every status transition — including the
  // final one, after which polling stops (otherwise the last poll could show stale "queued" rows).
  const c = batch.counts;
  const version = `${batch.status}:${c.total}:${c.completed}:${c.needs_review}:${c.failed}:${c.cancelled}`;
  const { data, isLoading } = useQuery({
    queryKey: ["batch-files", batch.id, status, page, version],
    placeholderData: keepPreviousData,
    queryFn: () =>
      get<Page<UploadedFile>>(`/uploads/${batch.id}/files`, {
        status: status === "all" ? undefined : (status as FileStatus),
        page,
        page_size: pageSize,
      }),
    refetchInterval: batch.status === "active" ? 2500 : false,
  });
  const retry = useMutation({
    mutationFn: (id: string) => post<UploadedFile>(`/uploads/files/${id}/retry`),
    onSuccess: (f) => {
      toast.success(`Retried ${f.original_filename}: ${f.status.replace("_", " ")}`);
      queryClient.invalidateQueries({ queryKey: ["batch-files", batch.id] });
      queryClient.invalidateQueries({ queryKey: ["batch", batch.id] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="flex items-center justify-between gap-2 border-b px-4 py-3">
        <h3 className="text-sm font-semibold">Files</h3>
        <Tabs value={status} onValueChange={(v) => { setStatus(v); setPage(1); }}>
          <TabsList>
            {FILTERS.map((f) => (
              <TabsTrigger key={f.value} value={f.value} className="text-xs">{f.label}</TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>
      {isLoading ? (
        <TableSkeleton rows={5} cols={4} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState title="No files" description="No files match this filter." />
      ) : (
        <>
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-4">File</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Size</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Details</TableHead>
                  <TableHead className="pr-4 text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((f) => (
                  <TableRow key={f.id}>
                    <TableCell className="max-w-[320px] pl-4">
                      <div className="flex items-center gap-2">
                        {f.kind === "archive" && <FileArchive className="size-4 shrink-0 text-muted-foreground" />}
                        <span className="truncate font-medium" title={f.archive_path ?? f.original_filename}>{f.original_filename}</span>
                      </div>
                      {f.archive_path && <p className="truncate text-xs text-muted-foreground" title={f.archive_path}>{f.archive_path}</p>}
                    </TableCell>
                    <TableCell><FileTypeBadge type={f.file_type} /></TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">{formatBytes(f.size_bytes)}</TableCell>
                    <TableCell><StatusBadge status={f.status} /></TableCell>
                    <TableCell className="max-w-[280px]">
                      {f.error_message ? (
                        <Tooltip>
                          <TooltipTrigger asChild><span className="line-clamp-1 text-xs text-red-700">{f.error_message}</span></TooltipTrigger>
                          <TooltipContent className="max-w-sm">{f.error_message}</TooltipContent>
                        </Tooltip>
                      ) : f.candidate_id ? (
                        <Link href={`/candidates/${f.candidate_id}`} className="text-xs text-primary hover:underline">View candidate</Link>
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </TableCell>
                    <TableCell className="pr-4 text-right">
                      {(f.status === "failed" || f.status === "cancelled") && f.kind === "resume" && (
                        <Button variant="ghost" size="xs" disabled={retry.isPending} onClick={() => retry.mutate(f.id)}>
                          <RotateCcw /> Retry
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Pagination page={page} pageSize={pageSize} total={data.total} onPageChange={setPage} />
        </>
      )}
    </div>
  );
}
