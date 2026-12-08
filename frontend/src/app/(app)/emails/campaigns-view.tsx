"use client";

import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Download, Loader2, Mail, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageBody, PageHeader, Pagination, StatusBadge } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { formData, SpreadsheetDrop } from "@/components/spreadsheet-drop";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, download, errorMessage, get } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import type { Campaign, Page } from "@/lib/types";

export function campaignProgress(c: Campaign): number {
  const done = c.counts.sent + c.counts.failed;
  return c.counts.sendable ? (done / c.counts.sendable) * 100 : 0;
}

export function CampaignsView() {
  const router = useRouter();
  const [page, setPage] = useState(1);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["campaigns", page],
    queryFn: () => get<Page<Campaign>>("/email/campaigns", { page, page_size: 20 }),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => (q.state.data?.items.some((c) => c.status === "sending") ? 3000 : false),
  });
  const create = useMutation({
    mutationFn: (f: File) => api<Campaign>("/email/campaigns", { method: "POST", body: formData(f, { name: name.trim() }) }),
    onSuccess: (c) => {
      const skipped = c.counts.skipped ? ` (${c.counts.skipped} skipped: invalid or duplicate)` : "";
      toast.success(`${formatNumber(c.counts.pending)} recipient(s) loaded${skipped}`);
      router.push(`/emails/${c.id}`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="Email campaigns"
        description="Upload a list of people, write one email with placeholders like {{name}} and {{company}}, and send a personalised copy to each."
        actions={
          <Button variant="outline" onClick={() => download("/email/campaigns/template")}>
            <Download /> Download recipients template
          </Button>
        }
      />
      <PageBody className="max-w-6xl">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><Plus className="size-4" /> New campaign</CardTitle>
            <CardDescription>
              The Excel file needs an <b>Email</b> column. <b>Name</b>, <b>Company</b> and <b>Position</b> (or Job Title) are optional,
              and every other column can be used in the email too.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4 md:grid-cols-[1fr_280px]">
            <SpreadsheetDrop file={file} onFile={setFile} disabled={create.isPending} />
            <div className="flex flex-col justify-end gap-3">
              <div className="grid gap-2">
                <Label htmlFor="campaign-name">Campaign name (optional)</Label>
                <Input id="campaign-name" value={name} maxLength={200} placeholder="e.g. December finance roles"
                  onChange={(e) => setName(e.target.value)} disabled={create.isPending} />
              </div>
              <Button size="lg" disabled={!file || create.isPending} onClick={() => file && create.mutate(file)}>
                {create.isPending ? <Loader2 className="animate-spin" /> : <Mail />} Load recipients
              </Button>
            </div>
          </CardContent>
        </Card>

        <div className="overflow-hidden rounded-xl border bg-card">
          {isLoading ? (
            <TableSkeleton rows={4} cols={5} />
          ) : error ? (
            <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
          ) : !data?.items.length ? (
            <EmptyState icon={Mail} title="No campaigns yet" description="Upload a recipients spreadsheet above to create your first campaign." />
          ) : (
            <>
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="pl-4">Campaign</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="w-[200px]">Progress</TableHead>
                      <TableHead>Sender</TableHead>
                      <TableHead className="pr-4">Created</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.items.map((c) => (
                      <TableRow key={c.id} className="cursor-pointer" onClick={() => router.push(`/emails/${c.id}`)}>
                        <TableCell className="pl-4">
                          <Link href={`/emails/${c.id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>{c.name}</Link>
                          <p className="text-xs text-muted-foreground">{c.source_filename}</p>
                        </TableCell>
                        <TableCell><StatusBadge status={c.status} /></TableCell>
                        <TableCell>
                          <div className="space-y-1">
                            <Progress value={campaignProgress(c)} aria-label="Sending progress" />
                            <p className="text-xs tabular-nums text-muted-foreground">
                              {formatNumber(c.counts.sent)} sent / {formatNumber(c.counts.sendable)}
                              {c.counts.failed > 0 && <span className="text-red-600"> · {formatNumber(c.counts.failed)} failed</span>}
                            </p>
                          </div>
                        </TableCell>
                        <TableCell className="max-w-[220px] truncate text-sm text-muted-foreground">{c.smtp_account_label ?? "—"}</TableCell>
                        <TableCell className="whitespace-nowrap pr-4 text-sm text-muted-foreground">
                          {formatDateTime(c.created_at)}
                          <p className="text-xs">{c.created_by_name}</p>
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
