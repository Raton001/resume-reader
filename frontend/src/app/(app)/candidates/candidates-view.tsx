"use client";

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Copy,
  Download,
  Eye,
  FilterX,
  MoreHorizontal,
  Pencil,
  Search,
  Trash2,
  UsersRound,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { useCan } from "@/components/auth-provider";
import { EditCandidateDialog, ExportMenu } from "@/components/candidate-dialogs";
import {
  ConfidenceBadge,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Pagination,
  PageBody,
  PageHeader,
  StatusBadge,
} from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { download, errorMessage, get, post } from "@/lib/api";
import { formatDate, formatNumber } from "@/lib/format";
import type { Candidate, CandidateFilters, CandidateStatus, Page } from "@/lib/types";
import { cn } from "@/lib/utils";

type SortKey = "full_name" | "email" | "phone" | "country_code" | "location" | "extraction_confidence" | "status" | "created_at";

function useDebounced<T>(value: T, ms = 300) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function SortHead({
  k,
  sort,
  order,
  onSort,
  children,
  className,
}: {
  k: SortKey;
  sort: SortKey;
  order: "asc" | "desc";
  onSort: (k: SortKey, order: "asc" | "desc") => void;
  children: React.ReactNode;
  className?: string;
}) {
  const active = sort === k;
  const Icon = !active ? ArrowUpDown : order === "asc" ? ArrowUp : ArrowDown;
  return (
    <TableHead className={className} aria-sort={active ? (order === "asc" ? "ascending" : "descending") : "none"}>
      <button
        type="button"
        className={cn("inline-flex items-center gap-1 hover:text-foreground", active && "text-foreground")}
        onClick={() => onSort(k, active && order === "asc" ? "desc" : "asc")}
      >
        {children}
        <Icon className="size-3.5 opacity-60" />
      </button>
    </TableHead>
  );
}

export function CandidatesView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const queryClient = useQueryClient();
  const canDelete = useCan("admin");

  // URL is the source of truth for filters, so views are shareable and the back button works.
  const filters: CandidateFilters = useMemo(
    () => ({
      q: params.get("q") || undefined,
      status: (params.get("status") as CandidateStatus) || undefined,
      batch_id: params.get("batch_id") || undefined,
      date_from: params.get("date_from") || undefined,
      date_to: params.get("date_to") || undefined,
      duplicates_only: params.get("duplicates_only") === "true" || undefined,
    }),
    [params],
  );
  const page = Number(params.get("page") || 1);
  const pageSize = Number(params.get("page_size") || 25);
  const sort = (params.get("sort") as SortKey) || "created_at";
  const order = (params.get("order") as "asc" | "desc") || "desc";

  function setParams(patch: Record<string, string | undefined>, resetPage = true) {
    const sp = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v) sp.set(k, v);
      else sp.delete(k);
    }
    if (resetPage && !("page" in patch)) sp.delete("page");
    router.replace(`${pathname}?${sp.toString()}`, { scroll: false });
  }

  const [search, setSearch] = useState(filters.q ?? "");
  const debounced = useDebounced(search);
  useEffect(() => {
    if ((debounced || undefined) !== filters.q) setParams({ q: debounced || undefined });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced]);

  const query = { ...filters, sort, order, page, page_size: pageSize };
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["candidates", query],
    queryFn: () => get<Page<Candidate>>("/candidates", query),
    placeholderData: keepPreviousData,
  });

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [editing, setEditing] = useState<Candidate | null>(null);
  const [deleting, setDeleting] = useState<string[] | null>(null);
  const hasFilters = Object.values(filters).some(Boolean);
  const items = data?.items ?? [];
  const allOnPage = items.length > 0 && items.every((c) => selected.has(c.id));

  function toggleAllOnPage(checked: boolean) {
    const next = new Set(selected);
    items.forEach((c) => (checked ? next.add(c.id) : next.delete(c.id)));
    setSelected(next);
  }

  async function selectAllMatching() {
    try {
      const ids = await post<string[]>("/candidates/ids", filters);
      setSelected(new Set(ids));
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  return (
    <>
      <PageHeader
        title="Candidates"
        description={data ? `${formatNumber(data.total)} candidate${data.total === 1 ? "" : "s"}${hasFilters ? " match your filters" : ""}` : "Loading…"}
        actions={<ExportMenu filters={filters} selectedIds={[...selected]} hasFilters={hasFilters} />}
      />
      <PageBody>
        <div className="flex flex-col gap-3 rounded-xl border bg-card p-3 lg:flex-row lg:items-center">
          <div className="relative flex-1">
            <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-8" placeholder="Search name, email, phone or location…" value={search}
              onChange={(e) => setSearch(e.target.value)} aria-label="Search candidates" />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Select value={filters.status ?? "all"} onValueChange={(v) => setParams({ status: v === "all" ? undefined : v })}>
              <SelectTrigger className="w-[150px]" aria-label="Filter by status"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All statuses</SelectItem>
                <SelectItem value="completed">Completed</SelectItem>
                <SelectItem value="needs_review">Needs review</SelectItem>
              </SelectContent>
            </Select>
            <div className="flex items-center gap-1.5">
              <Label htmlFor="date_from" className="sr-only">Uploaded from</Label>
              <Input id="date_from" type="date" className="w-[140px]" value={filters.date_from ?? ""}
                onChange={(e) => setParams({ date_from: e.target.value || undefined })} />
              <span className="text-xs text-muted-foreground">to</span>
              <Label htmlFor="date_to" className="sr-only">Uploaded to</Label>
              <Input id="date_to" type="date" className="w-[140px]" value={filters.date_to ?? ""}
                onChange={(e) => setParams({ date_to: e.target.value || undefined })} />
            </div>
            <label className="flex items-center gap-2 px-1 text-sm">
              <Switch checked={!!filters.duplicates_only}
                onCheckedChange={(v) => setParams({ duplicates_only: v ? "true" : undefined })} />
              Possible duplicates
            </label>
            {hasFilters && (
              <Button variant="ghost" size="sm" onClick={() => { setSearch(""); router.replace(pathname); }}>
                <FilterX /> Clear
              </Button>
            )}
          </div>
        </div>

        {filters.batch_id && (
          <div className="-mt-3 flex items-center gap-2 text-sm text-muted-foreground">
            Showing candidates from one upload batch
            <Badge variant="secondary" className="gap-1">
              <Link href={`/uploads/${filters.batch_id}`} className="hover:underline">View batch</Link>
              <button aria-label="Remove batch filter" onClick={() => setParams({ batch_id: undefined })}><X className="size-3" /></button>
            </Badge>
          </div>
        )}

        {selected.size > 0 && (
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-primary/30 bg-accent px-4 py-2.5 text-sm">
            <span className="font-medium">{formatNumber(selected.size)} selected</span>
            {data && allOnPage && selected.size < data.total && (
              <Button variant="link" size="sm" className="h-auto p-0" onClick={selectAllMatching}>
                Select all {formatNumber(data.total)} matching
              </Button>
            )}
            <div className="ml-auto flex gap-2">
              {canDelete && (
                <Button variant="outline" size="sm" className="text-destructive" onClick={() => setDeleting([...selected])}>
                  <Trash2 /> Delete selected
                </Button>
              )}
              <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>Clear selection</Button>
            </div>
          </div>
        )}

        <div className={cn("overflow-hidden rounded-xl border bg-card transition-opacity", isFetching && !isLoading && "opacity-70")}>
          {isLoading ? (
            <TableSkeleton rows={10} cols={7} />
          ) : error ? (
            <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
          ) : items.length === 0 ? (
            <EmptyState
              icon={UsersRound}
              title={hasFilters ? "No candidates match your filters" : "No candidates yet"}
              description={hasFilters ? "Try adjusting or clearing the filters." : "Upload resumes to start extracting candidates."}
              action={!hasFilters && <Button asChild size="sm"><Link href="/upload">Upload resumes</Link></Button>}
            />
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-10 pl-4">
                      <Checkbox checked={allOnPage} onCheckedChange={(v) => toggleAllOnPage(v === true)} aria-label="Select all on page" />
                    </TableHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="full_name">Candidate name</SortHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="email">Email</SortHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="phone">Contact number</SortHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="country_code">Code</SortHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="location">Location</SortHead>
                    <TableHead>Resume</TableHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="extraction_confidence">Confidence</SortHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="status">Status</SortHead>
                    <SortHead sort={sort} order={order} onSort={(k, o) => setParams({ sort: k, order: o }, false)} k="created_at">Uploaded</SortHead>
                    <TableHead className="sticky right-0 w-12 bg-card pr-4 shadow-[-8px_0_8px_-8px_rgba(0,0,0,0.08)]"><span className="sr-only">Actions</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((c) => (
                    <TableRow key={c.id} data-state={selected.has(c.id) ? "selected" : undefined}>
                      <TableCell className="pl-4">
                        <Checkbox checked={selected.has(c.id)} aria-label={`Select ${c.full_name ?? "candidate"}`}
                          onCheckedChange={(v) => {
                            const next = new Set(selected);
                            if (v === true) next.add(c.id);
                            else next.delete(c.id);
                            setSelected(next);
                          }} />
                      </TableCell>
                      <TableCell className="max-w-[200px]">
                        <div className="flex items-center gap-1.5">
                          <Link href={`/candidates/${c.id}`} className="truncate font-medium hover:underline">
                            {c.full_name ?? <span className="italic text-muted-foreground">Not detected</span>}
                          </Link>
                          {c.duplicate_count > 0 && (
                            <Tooltip>
                              <TooltipTrigger asChild>
                                <Link href="/duplicates" aria-label="Possible duplicate"><Copy className="size-3.5 text-amber-600" /></Link>
                              </TooltipTrigger>
                              <TooltipContent>Possible duplicate — review in Duplicate Records</TooltipContent>
                            </Tooltip>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="max-w-[200px] truncate">{c.email ?? <span className="text-muted-foreground">—</span>}</TableCell>
                      <TableCell className="whitespace-nowrap tabular-nums">{c.phone ?? <span className="text-muted-foreground">—</span>}</TableCell>
                      <TableCell className="tabular-nums text-muted-foreground">{c.phone_country_code ?? "—"}</TableCell>
                      <TableCell className="max-w-[140px] truncate" title={c.location ?? undefined}>{c.location ?? <span className="text-muted-foreground">—</span>}</TableCell>
                      <TableCell className="max-w-[140px] truncate text-muted-foreground" title={c.resume_filename ?? undefined}>{c.resume_filename ?? "—"}</TableCell>
                      <TableCell><ConfidenceBadge value={c.extraction_confidence} compact /></TableCell>
                      <TableCell><StatusBadge status={c.status} /></TableCell>
                      <TableCell className="whitespace-nowrap text-muted-foreground">{formatDate(c.created_at)}</TableCell>
                      <TableCell className="sticky right-0 bg-card pr-4 shadow-[-8px_0_8px_-8px_rgba(0,0,0,0.08)]">
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon-sm" aria-label="Actions"><MoreHorizontal /></Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem asChild><Link href={`/candidates/${c.id}`}><Eye /> View details & text</Link></DropdownMenuItem>
                            <DropdownMenuItem onClick={() => setEditing(c)}><Pencil /> Edit</DropdownMenuItem>
                            <DropdownMenuItem onClick={() => download(`/candidates/${c.id}/resume`)}><Download /> Download resume</DropdownMenuItem>
                            {canDelete && (
                              <>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem variant="destructive" onClick={() => setDeleting([c.id])}><Trash2 /> Delete</DropdownMenuItem>
                              </>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          {data && data.total > 0 && (
            <Pagination page={page} pageSize={pageSize} total={data.total}
              onPageChange={(p) => setParams({ page: String(p) }, false)}
              onPageSizeChange={(s) => setParams({ page_size: String(s) })} pageSizes={[25, 50, 100, 200]} />
          )}
        </div>
      </PageBody>

      <EditCandidateDialog candidate={editing} open={!!editing} onOpenChange={(o) => !o && setEditing(null)} />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete ${deleting?.length === 1 ? "this candidate" : `${deleting?.length} candidates`}?`}
        description="Deleted candidates are hidden immediately and permanently purged (including resume files) after 30 days."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          try {
            const res = await post<{ detail: string }>("/candidates/bulk-delete", { ids: deleting });
            toast.success(res.detail);
            setSelected(new Set());
            await queryClient.invalidateQueries({ queryKey: ["candidates"] });
            queryClient.invalidateQueries({ queryKey: ["dashboard"] });
          } catch (e) {
            toast.error(errorMessage(e));
          }
        }}
      />
    </>
  );
}
