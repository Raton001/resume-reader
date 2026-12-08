"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Ban,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Mail,
  Pause,
  Play,
  RotateCcw,
  Send,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { useCan } from "@/components/auth-provider";
import { ConfirmDialog, EmptyState, ErrorState, PageBody, PageHeader, Pagination, StatusBadge } from "@/components/common";
import { PageSkeleton, TableSkeleton } from "@/components/page-skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { del, errorMessage, get, patch, post } from "@/lib/api";
import { formatDateTime, formatNumber } from "@/lib/format";
import type { Campaign, EmailPreview, Page, Recipient, RecipientStatus, SmtpAccount } from "@/lib/types";

import { campaignProgress } from "../campaigns-view";

const STANDARD_FIELDS = ["name", "first_name", "email", "company", "position"];
const EDITABLE = ["draft", "paused"];

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function CampaignDetailView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState<"cancel" | "delete" | null>(null);
  const { data: campaign, isLoading, error, refetch } = useQuery({
    queryKey: ["campaign", id],
    queryFn: () => get<Campaign>(`/email/campaigns/${id}`),
    refetchInterval: (q) => (q.state.data?.status === "sending" ? 2000 : false),
  });

  const action = useMutation({
    mutationFn: (path: string) => post<Campaign>(`/email/campaigns/${id}/${path}`),
    onSuccess: (c) => {
      queryClient.setQueryData(["campaign", id], c);
      queryClient.invalidateQueries({ queryKey: ["campaign-recipients", id] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  if (isLoading) return <PageSkeleton />;
  if (error || !campaign) {
    return (
      <>
        <PageHeader title="Campaign" />
        <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
      </>
    );
  }

  const editable = EDITABLE.includes(campaign.status);
  return (
    <>
      <PageHeader
        title={campaign.name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={campaign.status} />
            <span>{campaign.source_filename}</span>
            <span>· created {formatDateTime(campaign.created_at)}{campaign.created_by_name && ` by ${campaign.created_by_name}`}</span>
          </span>
        }
        actions={
          <>
            <Button variant="outline" asChild><Link href="/emails"><ArrowLeft /> All campaigns</Link></Button>
            {campaign.status !== "sending" && (
              <Button variant="ghost" size="icon" aria-label="Delete campaign" onClick={() => setConfirm("delete")}><Trash2 /></Button>
            )}
          </>
        }
      />
      <PageBody className="max-w-7xl">
        <StatusPanel campaign={campaign} busy={action.isPending} onAction={(p) => action.mutate(p)} onCancel={() => setConfirm("cancel")} />
        {editable ? (
          <Editor key={campaign.id} campaign={campaign} />
        ) : (
          <SentTemplate campaign={campaign} />
        )}
        <Recipients campaign={campaign} />
      </PageBody>

      <ConfirmDialog
        open={confirm === "cancel"}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Cancel this campaign?"
        description={`${formatNumber(campaign.counts.pending)} recipient(s) who have not been emailed yet will be skipped. Emails already sent cannot be recalled.`}
        confirmLabel="Cancel campaign"
        destructive
        onConfirm={() => action.mutateAsync("cancel")}
      />
      <ConfirmDialog
        open={confirm === "delete"}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Delete this campaign?"
        description="The campaign and its recipient list are removed from this page."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          try {
            await del(`/email/campaigns/${id}`);
            toast.success("Campaign deleted");
            queryClient.invalidateQueries({ queryKey: ["campaigns"] });
            router.push("/emails");
          } catch (e) {
            toast.error(errorMessage(e));
          }
        }}
      />
    </>
  );
}

// --------------------------------------------------------------------------- status & progress
function StatusPanel({
  campaign: c,
  busy,
  onAction,
  onCancel,
}: {
  campaign: Campaign;
  busy: boolean;
  onAction: (path: string) => void;
  onCancel: () => void;
}) {
  const tiles: { label: string; value: number; className: string }[] = [
    { label: "Recipients", value: c.counts.sendable, className: "text-foreground" },
    { label: "Waiting", value: c.counts.pending + c.counts.sending, className: "text-blue-700" },
    { label: "Sent", value: c.counts.sent, className: "text-emerald-700" },
    { label: "Failed", value: c.counts.failed, className: "text-red-700" },
    { label: "Skipped", value: c.counts.skipped, className: "text-zinc-600" },
  ];
  const canRetry = c.counts.failed > 0 && (c.status === "completed" || c.status === "paused");
  return (
    <Card>
      <CardContent className="space-y-4">
        {c.status === "paused" && c.status_reason && (
          <Alert>
            <AlertTriangle />
            <AlertTitle>Sending is paused</AlertTitle>
            <AlertDescription>{c.status_reason}</AlertDescription>
          </Alert>
        )}
        {c.status !== "draft" && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-sm">
              <span className="flex items-center gap-2 font-medium">
                {c.status === "sending" && <Loader2 className="size-4 animate-spin text-primary" />}
                {c.status === "sending" ? `Sending from ${c.smtp_account_label ?? "sender"}…` : c.status === "completed" ? "Finished" : c.status === "cancelled" ? "Cancelled" : "Paused"}
              </span>
              <span className="tabular-nums text-muted-foreground">{Math.round(campaignProgress(c))}%</span>
            </div>
            <Progress value={campaignProgress(c)} aria-label="Sending progress" />
          </div>
        )}
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {tiles.map((t) => (
            <div key={t.label} className="rounded-lg border bg-muted/30 px-3 py-2.5">
              <dt className="text-xs text-muted-foreground">{t.label}</dt>
              <dd className={`text-lg font-semibold tabular-nums ${t.className}`}>{formatNumber(t.value)}</dd>
            </div>
          ))}
        </dl>
        {(c.status === "sending" || canRetry || c.status === "paused") && (
          <div className="flex flex-wrap gap-2">
            {c.status === "sending" && (
              <Button variant="outline" disabled={busy} onClick={() => onAction("pause")}><Pause /> Pause</Button>
            )}
            {canRetry && (
              <Button variant="outline" disabled={busy} onClick={() => onAction("retry-failed")}><RotateCcw /> Retry {formatNumber(c.counts.failed)} failed</Button>
            )}
            {c.status !== "draft" && (
              <Button variant="ghost" className="text-destructive" disabled={busy} onClick={onCancel}><Ban /> Cancel campaign</Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// --------------------------------------------------------------------------- editor
function Editor({ campaign }: { campaign: Campaign }) {
  const queryClient = useQueryClient();
  const isAdmin = useCan("admin");
  const [name, setName] = useState(campaign.name);
  const [subject, setSubject] = useState(campaign.subject_template);
  const [body, setBody] = useState(campaign.body_template);
  const [accountId, setAccountId] = useState<string | null>(campaign.smtp_account_id);
  const [index, setIndex] = useState(0);
  const [saving, setSaving] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [confirmStart, setConfirmStart] = useState(false);
  const [testing, setTesting] = useState(false);
  const subjectRef = useRef<HTMLInputElement>(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  // Where the next placeholder goes: the last caret position in the subject or body. Tracked on every
  // selection change, so it survives focus moving elsewhere (e.g. the sender dropdown returning focus).
  const caret = useRef<{ field: "subject" | "body"; start: number; end: number } | null>(null);
  function trackCaret(e: React.SyntheticEvent<HTMLInputElement | HTMLTextAreaElement>) {
    const field = e.currentTarget.id === "c-subject" ? "subject" : "body";
    caret.current = { field, start: e.currentTarget.selectionStart ?? 0, end: e.currentTarget.selectionEnd ?? 0 };
  }

  const senders = useQuery({ queryKey: ["email-senders"], queryFn: () => get<SmtpAccount[]>("/email/senders") });
  const usable = (senders.data ?? []).filter((s) => s.is_active || s.id === accountId);
  const sender = senders.data?.find((s) => s.id === accountId);

  // Autosave shortly after the user stops typing. Debounce a string key: a fresh object every render would
  // re-arm the timer forever.
  type Draft = { name: string; subject: string; body: string; accountId: string | null };
  const draftKey = JSON.stringify({ name, subject, body, accountId } satisfies Draft);
  const savedKey = useRef(draftKey);
  const debouncedDraft = useDebounced(draftKey, 700);
  async function save(key = draftKey) {
    const values = JSON.parse(key) as Draft;
    savedKey.current = key;
    setSaving("saving");
    try {
      const c = await patch<Campaign>(`/email/campaigns/${campaign.id}`, {
        name: values.name.trim() || undefined,
        subject_template: values.subject,
        body_template: values.body,
        smtp_account_id: values.accountId,
      });
      queryClient.setQueryData(["campaign", campaign.id], c);
      setSaving("saved");
      return true;
    } catch (e) {
      setSaving("error");
      toast.error(errorMessage(e));
      return false;
    }
  }
  useEffect(() => {
    if (debouncedDraft !== savedKey.current) save(debouncedDraft);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedDraft]);

  const previewKey = useDebounced(JSON.stringify({ subject_template: subject, body_template: body, index }), 300);
  const preview = useQuery({
    queryKey: ["campaign-preview", campaign.id, previewKey],
    queryFn: () => post<EmailPreview>(`/email/campaigns/${campaign.id}/preview`, JSON.parse(previewKey)),
    placeholderData: keepPreviousData,
  });
  const p = preview.data;

  function insert(key: string) {
    const token = `{{${key}}}`;
    const field = caret.current?.field ?? "body";
    const target = field === "subject" ? subjectRef.current : bodyRef.current;
    const value = field === "subject" ? subject : body;
    const set = field === "subject" ? setSubject : setBody;
    const start = Math.min(caret.current?.start ?? value.length, value.length);
    const end = Math.min(caret.current?.end ?? value.length, value.length);
    set(value.slice(0, start) + token + value.slice(end));
    caret.current = { field, start: start + token.length, end: start + token.length };
    requestAnimationFrame(() => {
      target?.focus();
      target?.setSelectionRange(start + token.length, start + token.length);
    });
  }

  async function testSend() {
    setTesting(true);
    try {
      if (!(await save())) return;
      const res = await post<{ detail: string }>(`/email/campaigns/${campaign.id}/test-send`, { index });
      toast.success(res.detail);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setTesting(false);
    }
  }

  async function start() {
    if (!(await save())) return;
    try {
      const c = await post<Campaign>(`/email/campaigns/${campaign.id}/start`);
      queryClient.setQueryData(["campaign", campaign.id], c);
      queryClient.invalidateQueries({ queryKey: ["campaign-recipients", campaign.id] });
      toast.success(c.status === "completed" ? "All emails sent" : "Sending started — you can leave this page.");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  const placeholders = [...new Set([...STANDARD_FIELDS, ...campaign.columns])];
  const blockers = [
    !accountId && "Choose a sender",
    !subject.trim() && "Write a subject",
    !body.trim() && "Write the email body",
    p?.unknown.length && `Fix unknown placeholder(s): ${p.unknown.map((u) => `{{${u}}}`).join(", ")}`,
    campaign.counts.pending === 0 && "No recipients left to send to",
  ].filter(Boolean) as string[];
  const resuming = campaign.status === "paused";

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center justify-between">
            Compose
            <span className="text-xs font-normal text-muted-foreground">
              {saving === "saving" ? "Saving…" : saving === "saved" ? "All changes saved" : saving === "error" ? "Not saved" : ""}
            </span>
          </CardTitle>
          <CardDescription>Click a placeholder to insert it where your cursor is. Add a fallback for empty cells: {"{{company | your company}}"}.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-2">
            <Label htmlFor="c-name">Campaign name</Label>
            <Input id="c-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="grid gap-2">
            <Label>Send from</Label>
            {senders.data && !senders.data.length ? (
              <p className="rounded-md border border-dashed px-3 py-2 text-sm text-muted-foreground">
                No sender accounts yet.{" "}
                {isAdmin ? <Link href="/email-senders" className="font-medium text-primary underline">Import SMTP accounts</Link> : "Ask an administrator to add one."}
              </p>
            ) : (
              <Select value={accountId ?? ""} onValueChange={(v) => setAccountId(v)}>
                <SelectTrigger className="w-full" aria-label="Sender account"><SelectValue placeholder="Choose a sender account" /></SelectTrigger>
                <SelectContent>
                  {usable.map((s) => (
                    <SelectItem key={s.id} value={s.id} disabled={!s.is_active}>
                      {s.from_name ? `${s.from_name} <${s.from_email}>` : s.from_email}
                      <span className="text-muted-foreground"> · {formatNumber(s.sent_last_24h)}/{formatNumber(s.daily_limit)} today</span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            {sender && campaign.counts.pending > sender.daily_limit - sender.sent_last_24h && (
              <p className="text-xs text-amber-700">
                This sender can send {formatNumber(Math.max(0, sender.daily_limit - sender.sent_last_24h))} more email(s) in the next 24 hours;
                sending will pause when the limit is reached and you can resume later.
              </p>
            )}
          </div>
          <div className="grid gap-2">
            <Label htmlFor="c-subject">Subject</Label>
            <Input id="c-subject" ref={subjectRef} value={subject} maxLength={998} onSelect={trackCaret}
              onKeyUp={trackCaret} onChange={(e) => { trackCaret(e); setSubject(e.target.value); }} />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="c-body">Message</Label>
            <Textarea id="c-body" ref={bodyRef} value={body} rows={14} maxLength={50_000} className="font-mono text-sm"
              onSelect={trackCaret} onKeyUp={trackCaret}
              onChange={(e) => { trackCaret(e); setBody(e.target.value); }} />
          </div>
          <div className="space-y-1.5">
            <p className="text-xs font-medium text-muted-foreground">Placeholders from your spreadsheet</p>
            <div className="flex flex-wrap gap-1.5">
              {placeholders.map((k) => (
                <button key={k} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => insert(k)}
                  className="rounded-md bg-muted px-2 py-0.5 font-mono text-xs text-foreground hover:bg-accent">
                  {`{{${k}}}`}
                </button>
              ))}
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="space-y-4">
        <Card className="gap-0 overflow-hidden py-0">
          <div className="flex items-center justify-between border-b px-4 py-2.5">
            <p className="text-sm font-medium">Preview</p>
            <div className="flex items-center gap-1 text-xs text-muted-foreground">
              <Button variant="ghost" size="icon-xs" aria-label="Previous recipient" disabled={index <= 0} onClick={() => setIndex((i) => Math.max(0, i - 1))}><ChevronLeft /></Button>
              <span className="tabular-nums">{p?.total ? `${Math.min(index, p.total - 1) + 1} of ${formatNumber(p.total)}` : "—"}</span>
              <Button variant="ghost" size="icon-xs" aria-label="Next recipient" disabled={!p || index >= p.total - 1} onClick={() => setIndex((i) => Math.min(i + 1, Math.max((p?.total ?? 1) - 1, 0)))}><ChevronRight /></Button>
            </div>
          </div>
          {p ? (
            <div className="space-y-3 px-4 py-4">
              <dl className="grid grid-cols-[64px_1fr] gap-x-2 gap-y-1 text-sm">
                <dt className="text-muted-foreground">From</dt>
                <dd className="truncate">{sender ? (sender.from_name ? `${sender.from_name} <${sender.from_email}>` : sender.from_email) : "—"}</dd>
                <dt className="text-muted-foreground">To</dt>
                <dd className="truncate">{p.to_name ? `${p.to_name} <${p.to_email}>` : p.to_email ?? "—"} {p.row_number && <span className="text-xs text-muted-foreground">(row {p.row_number})</span>}</dd>
                <dt className="text-muted-foreground">Subject</dt>
                <dd className="font-medium">{p.subject || <span className="text-muted-foreground">(empty)</span>}</dd>
              </dl>
              <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-lg border bg-muted/30 p-3 font-sans text-sm leading-relaxed">{p.body}</pre>
              {p.unknown.length > 0 && (
                <p className="text-xs font-medium text-red-600">
                  Unknown placeholder(s) {p.unknown.map((u) => `{{${u}}}`).join(", ")} — no column with that name.
                </p>
              )}
              {p.missing.length > 0 && (
                <p className="text-xs text-amber-700">
                  This recipient has no value for {p.missing.map((u) => `{{${u}}}`).join(", ")}; it will be left blank. Add a fallback like {`{{${p.missing[0]} | …}}`}.
                </p>
              )}
            </div>
          ) : (
            <div className="px-4 py-10 text-center text-sm text-muted-foreground">Loading preview…</div>
          )}
        </Card>

        <Card>
          <CardContent className="space-y-3">
            {blockers.length > 0 && (
              <ul className="list-disc space-y-0.5 pl-4 text-xs text-muted-foreground">
                {blockers.map((b) => <li key={b}>{b}</li>)}
              </ul>
            )}
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" disabled={!accountId || testing || !p?.total} onClick={testSend}>
                {testing ? <Loader2 className="animate-spin" /> : <Mail />} Send test to me
              </Button>
              <Button className="flex-1" disabled={blockers.length > 0} onClick={() => setConfirmStart(true)}>
                {resuming ? <Play /> : <Send />}
                {resuming ? "Resume sending" : `Send to ${formatNumber(campaign.counts.pending)} recipient(s)`}
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>

      <ConfirmDialog
        open={confirmStart}
        onOpenChange={setConfirmStart}
        title={resuming ? "Resume sending?" : `Send ${formatNumber(campaign.counts.pending)} email(s)?`}
        description={
          <>
            Each recipient gets a personalised copy from <b>{sender?.from_email}</b>. Sending runs in the background, about one email per second;
            you can pause or cancel at any time, but emails already sent cannot be recalled.
          </>
        }
        confirmLabel={resuming ? "Resume" : "Start sending"}
        onConfirm={start}
      />
    </div>
  );
}

function SentTemplate({ campaign }: { campaign: Campaign }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Message</CardTitle>
        <CardDescription>
          {campaign.status === "sending" ? "Pause the campaign to edit the message." : "The template used for this campaign."} Sender: {campaign.smtp_account_label ?? "—"}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        <p className="text-sm"><span className="text-muted-foreground">Subject:</span> <span className="font-mono">{campaign.subject_template}</span></p>
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-lg border bg-muted/30 p-3 font-mono text-sm">{campaign.body_template}</pre>
      </CardContent>
    </Card>
  );
}

// --------------------------------------------------------------------------- recipients
const TABS: { value: "all" | RecipientStatus; label: string }[] = [
  { value: "all", label: "All" },
  { value: "pending", label: "Waiting" },
  { value: "sent", label: "Sent" },
  { value: "failed", label: "Failed" },
  { value: "skipped", label: "Skipped" },
];

function Recipients({ campaign }: { campaign: Campaign }) {
  const [tab, setTab] = useState<"all" | RecipientStatus>("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [search, setSearch] = useState("");
  const q = useDebounced(search, 300);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["campaign-recipients", campaign.id, tab, page, pageSize, q],
    queryFn: () =>
      get<Page<Recipient>>(`/email/campaigns/${campaign.id}/recipients`, {
        status: tab === "all" ? undefined : tab, page, page_size: pageSize, q,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: campaign.status === "sending" ? 3000 : false,
  });

  return (
    <Card className="gap-0 py-0">
      <div className="flex flex-col gap-3 border-b px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs value={tab} onValueChange={(v) => { setTab(v as typeof tab); setPage(1); }}>
          <TabsList>
            {TABS.map((t) => <TabsTrigger key={t.value} value={t.value}>{t.label}</TabsTrigger>)}
          </TabsList>
        </Tabs>
        <Input className="sm:w-64" placeholder="Search name, email, company" value={search}
          onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
      </div>
      {isLoading ? (
        <TableSkeleton rows={5} cols={6} />
      ) : error ? (
        <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
      ) : !data?.items.length ? (
        <EmptyState icon={Mail} title="No recipients here" description={q ? "No recipients match your search." : "Nothing in this list."} />
      ) : (
        <>
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-16 pl-4">Row</TableHead>
                  <TableHead>Recipient</TableHead>
                  <TableHead>Company</TableHead>
                  <TableHead>Position</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="pr-4">Details</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="pl-4 tabular-nums text-muted-foreground">{r.row_number}</TableCell>
                    <TableCell>
                      <p className="font-medium">{r.name ?? "—"}</p>
                      <p className="text-xs text-muted-foreground">{r.email}</p>
                    </TableCell>
                    <TableCell className="text-sm">{r.company ?? "—"}</TableCell>
                    <TableCell className="text-sm">{r.position ?? "—"}</TableCell>
                    <TableCell><StatusBadge status={r.status} label={r.status === "pending" ? "Waiting" : undefined} /></TableCell>
                    <TableCell className="max-w-[320px] pr-4 text-xs text-muted-foreground">
                      {r.status === "sent" ? formatDateTime(r.sent_at) : r.error ?? ""}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Pagination page={page} pageSize={pageSize} total={data.total} onPageChange={setPage}
            onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} pageSizes={[25, 50, 100, 200]} />
        </>
      )}
    </Card>
  );
}
