"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, GitMerge, Loader2, ScanSearch, SplitSquareHorizontal } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { ConfidenceBadge, EmptyState, ErrorState, Pagination, PageBody, PageHeader, StatusBadge } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { errorMessage, get, post } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import type { Candidate, Duplicate, Page } from "@/lib/types";
import { cn } from "@/lib/utils";

const FIELDS = [
  { key: "full_name", label: "Name" },
  { key: "email", label: "Email" },
  { key: "phone", label: "Phone" },
  { key: "location", label: "Location" },
] as const;
type FieldKey = (typeof FIELDS)[number]["key"];

function CandidateColumn({ c, label, reasons }: { c: Candidate; label: string; reasons: string[] }) {
  return (
    <div className="min-w-0 flex-1 space-y-2 rounded-lg border bg-muted/20 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
        <StatusBadge status={c.status} />
      </div>
      <Link href={`/candidates/${c.id}`} className="block truncate font-semibold hover:underline">{c.full_name ?? "Unnamed candidate"}</Link>
      <dl className="space-y-1 text-sm">
        <div className="flex gap-2"><dt className="w-16 shrink-0 text-muted-foreground">Email</dt>
          <dd className={cn("truncate", reasons.includes("email") && "rounded bg-amber-100 px-1 font-medium")}>{c.email ?? "—"}</dd></div>
        <div className="flex gap-2"><dt className="w-16 shrink-0 text-muted-foreground">Phone</dt>
          <dd className={cn("truncate tabular-nums", reasons.includes("phone") && "rounded bg-amber-100 px-1 font-medium")}>{c.phone ?? "—"}</dd></div>
        <div className="flex gap-2"><dt className="w-16 shrink-0 text-muted-foreground">Location</dt><dd className="truncate">{c.location ?? "—"}</dd></div>
        <div className="flex gap-2"><dt className="w-16 shrink-0 text-muted-foreground">Resume</dt><dd className="truncate">{c.resume_filename ?? "—"}</dd></div>
        <div className="flex gap-2"><dt className="w-16 shrink-0 text-muted-foreground">Added</dt><dd>{formatDate(c.created_at)}</dd></div>
        <div className="flex items-center gap-2"><dt className="w-16 shrink-0 text-muted-foreground">Conf.</dt><dd><ConfidenceBadge value={c.extraction_confidence} /></dd></div>
      </dl>
    </div>
  );
}

function MergeDialog({ dup, onClose }: { dup: Duplicate | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [primary, setPrimary] = useState<"a" | "b">("b");
  const [picks, setPicks] = useState<Record<FieldKey, "a" | "b">>({ full_name: "b", email: "b", phone: "b", location: "b" });
  const merge = useMutation({
    mutationFn: () => {
      const a = dup!.candidate, b = dup!.duplicate_of;
      const keep = primary === "a" ? a : b;
      const drop = primary === "a" ? b : a;
      const overrides: Record<string, string> = {};
      for (const f of FIELDS) {
        const v = (picks[f.key] === "a" ? a : b)[f.key];
        if (v && v !== keep[f.key]) overrides[f.key] = v;
      }
      return post<Candidate>("/candidates/merge", { primary_id: keep.id, secondary_ids: [drop.id], ...overrides });
    },
    onSuccess: () => {
      toast.success("Records merged. All source resumes were kept on the merged record.");
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
      queryClient.invalidateQueries({ queryKey: ["candidates"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (!dup) return null;
  const sides = { a: dup.candidate, b: dup.duplicate_of };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Merge duplicate records</DialogTitle>
          <DialogDescription>
            Choose which value to keep for each field. The other record is archived (not deleted) and its resume stays attached to the merged candidate.
          </DialogDescription>
        </DialogHeader>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="py-2 pr-3 font-medium">Field</th>
                <th className="py-2 pr-3 font-medium">Older record</th>
                <th className="py-2 font-medium">Newer record</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              <tr>
                <td className="py-2 pr-3 font-medium">Keep as primary</td>
                {(["b", "a"] as const).map((s) => (
                  <td key={s} className="py-2 pr-3">
                    <label className="flex items-center gap-2">
                      <input type="radio" name="primary" checked={primary === s} onChange={() => setPrimary(s)} className="accent-primary" />
                      {s === "b" ? "Older" : "Newer"}
                    </label>
                  </td>
                ))}
              </tr>
              {FIELDS.map((f) => (
                <tr key={f.key}>
                  <td className="py-2 pr-3 font-medium">{f.label}</td>
                  {(["b", "a"] as const).map((s) => (
                    <td key={s} className="py-2 pr-3">
                      <label className={cn("flex items-center gap-2", !sides[s][f.key] && "text-muted-foreground")}>
                        <input type="radio" name={f.key} disabled={!sides[s][f.key]} checked={picks[f.key] === s}
                          onChange={() => setPicks((p) => ({ ...p, [f.key]: s }))} className="accent-primary" />
                        <span className="truncate">{sides[s][f.key] ?? "—"}</span>
                      </label>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={() => merge.mutate()} disabled={merge.isPending}>
            {merge.isPending ? <Loader2 className="animate-spin" /> : <GitMerge />} Merge records
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function DuplicatesView() {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const [merging, setMerging] = useState<Duplicate | null>(null);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["duplicates", status, page],
    queryFn: () => get<Page<Duplicate>>("/duplicates", { status, page, page_size: 10 }),
    placeholderData: keepPreviousData,
  });
  const detect = useMutation({
    mutationFn: () => post<{ new_pairs: number }>("/candidates/detect-duplicates"),
    onSuccess: (r) => {
      toast.success(r.new_pairs ? `Found ${r.new_pairs} new possible duplicate(s)` : "No new duplicates found");
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const dismiss = useMutation({
    mutationFn: (id: string) => post(`/duplicates/${id}/dismiss`),
    onSuccess: () => {
      toast.success("Marked as different people — both records kept");
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <>
      <PageHeader
        title="Duplicate records"
        description="Candidates sharing a normalized email address or international phone number. Nothing is merged or deleted automatically."
        actions={
          <Button variant="outline" onClick={() => detect.mutate()} disabled={detect.isPending}>
            {detect.isPending ? <Loader2 className="animate-spin" /> : <ScanSearch />} Scan for duplicates
          </Button>
        }
      />
      <PageBody>
        <Tabs value={status} onValueChange={(v) => { setStatus(v); setPage(1); }}>
          <TabsList>
            <TabsTrigger value="pending">Needs review</TabsTrigger>
            <TabsTrigger value="merged">Merged</TabsTrigger>
            <TabsTrigger value="dismissed">Kept separate</TabsTrigger>
          </TabsList>
        </Tabs>
        {isLoading ? (
          <div className="rounded-xl border bg-card"><TableSkeleton rows={4} cols={2} /></div>
        ) : error ? (
          <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
        ) : !data?.items.length ? (
          <div className="rounded-xl border bg-card">
            <EmptyState icon={Copy} title={status === "pending" ? "No duplicates to review" : "Nothing here yet"}
              description={status === "pending" ? "Possible duplicates are detected automatically while resumes are processed." : undefined} />
          </div>
        ) : (
          <div className="space-y-4">
            {data.items.map((d) => (
              <div key={d.id} className="rounded-xl border bg-card p-4">
                <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
                  <span className="font-medium">Matched on</span>
                  {d.match_reasons.map((r) => <Badge key={r} variant="secondary" className="capitalize">{r}</Badge>)}
                  <span className="text-muted-foreground">· detected {formatDateTime(d.created_at)}</span>
                  {status === "pending" && (
                    <div className="ml-auto flex gap-2">
                      <Button variant="outline" size="sm" disabled={dismiss.isPending} onClick={() => dismiss.mutate(d.id)}>
                        <SplitSquareHorizontal /> Keep separate
                      </Button>
                      <Button size="sm" onClick={() => setMerging(d)}><GitMerge /> Merge…</Button>
                    </div>
                  )}
                </div>
                <div className="flex flex-col gap-3 md:flex-row">
                  <CandidateColumn c={d.duplicate_of} label="Older record" reasons={d.match_reasons} />
                  <CandidateColumn c={d.candidate} label="Newer record" reasons={d.match_reasons} />
                </div>
              </div>
            ))}
            <div className="rounded-xl border bg-card">
              <Pagination page={page} pageSize={10} total={data.total} onPageChange={setPage} />
            </div>
          </div>
        )}
      </PageBody>
      {merging && <MergeDialog key={merging.id} dup={merging} onClose={() => setMerging(null)} />}
    </>
  );
}
