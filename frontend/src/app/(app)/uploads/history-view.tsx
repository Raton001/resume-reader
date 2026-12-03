"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileArchive, FileSpreadsheet, History, Search, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useExport } from "@/components/candidate-dialogs";
import { EmptyState, ErrorState, Pagination, PageBody, PageHeader, StatusBadge } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { errorMessage, get } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import type { Batch, Page } from "@/lib/types";

export function HistoryView() {
  const router = useRouter();
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const exp = useExport();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["batches", page, q],
    queryFn: () => get<Page<Batch>>("/uploads", { page, page_size: 20, q }),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.items.some((b) => b.status === "active") ? 3000 : false),
  });

  return (
    <>
      <PageHeader
        title="Upload history"
        description="Every upload batch, its archives and processing results."
        actions={<Button asChild><Link href="/upload"><Upload /> New upload</Link></Button>}
      />
      <PageBody>
        <div className="relative max-w-sm">
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-8" placeholder="Search batch name…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        </div>
        <div className="overflow-hidden rounded-xl border bg-card">
          {isLoading ? (
            <TableSkeleton rows={6} cols={6} />
          ) : error ? (
            <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
          ) : !data?.items.length ? (
            <EmptyState icon={History} title="No uploads yet" description="Your upload batches will appear here."
              action={<Button size="sm" asChild><Link href="/upload">Upload resumes</Link></Button>} />
          ) : (
            <>
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="pl-4">Batch</TableHead>
                      <TableHead>Archives</TableHead>
                      <TableHead>Uploaded</TableHead>
                      <TableHead className="text-right">Detected</TableHead>
                      <TableHead className="text-right">Processed</TableHead>
                      <TableHead className="text-right">Failed</TableHead>
                      <TableHead className="w-[180px]">Progress</TableHead>
                      <TableHead className="pr-4 text-right">Export</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.items.map((b) => (
                      <TableRow key={b.id} className="cursor-pointer" onClick={() => router.push(`/uploads/${b.id}`)}>
                        <TableCell className="max-w-[240px] pl-4">
                          <p className="truncate font-medium">{b.name}</p>
                          <p className="text-xs text-muted-foreground">{b.created_by_name ?? "—"}</p>
                        </TableCell>
                        <TableCell className="max-w-[200px]">
                          {b.archive_filenames.length ? (
                            <span className="flex items-center gap-1.5 truncate text-sm" title={b.archive_filenames.join(", ")}>
                              <FileArchive className="size-3.5 shrink-0 text-violet-600" />{b.archive_filenames.join(", ")}
                            </span>
                          ) : <span className="text-muted-foreground">—</span>}
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-muted-foreground">{formatDateTime(b.created_at)}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatNumber(b.counts.total)}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatNumber(b.counts.completed + b.counts.needs_review)}</TableCell>
                        <TableCell className="text-right tabular-nums">{b.counts.failed ? <span className="text-red-600">{formatNumber(b.counts.failed)}</span> : 0}</TableCell>
                        <TableCell>
                          <div className="flex items-center gap-2">
                            {b.status === "completed" ? <StatusBadge status="completed" /> : b.status === "cancelled" ? <StatusBadge status="cancelled" /> : (
                              <><Progress value={b.counts.progress} className="h-1.5" /><span className="w-9 text-xs tabular-nums text-muted-foreground">{Math.round(b.counts.progress)}%</span></>
                            )}
                          </div>
                        </TableCell>
                        <TableCell className="pr-4 text-right">
                          <Button variant="ghost" size="sm" disabled={exp.isPending || !(b.counts.completed + b.counts.needs_review)}
                            onClick={(e) => { e.stopPropagation(); exp.mutate({ scope: "batch", batch_id: b.id }); }}>
                            <FileSpreadsheet /> Excel
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <Pagination page={page} pageSize={20} total={data.total} onPageChange={setPage} />
            </>
          )}
        </div>
      </PageBody>
    </>
  );
}
