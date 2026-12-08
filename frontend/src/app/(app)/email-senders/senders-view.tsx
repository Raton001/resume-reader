"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, Loader2, MoreHorizontal, Server, ShieldAlert, Upload, XCircle } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { useCan } from "@/components/auth-provider";
import { ConfirmDialog, EmptyState, ErrorState, PageBody, PageHeader } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { formData, SpreadsheetDrop } from "@/components/spreadsheet-drop";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api, del, download, errorMessage, get, patch, post } from "@/lib/api";
import { formatNumber, formatRelative } from "@/lib/format";
import type { SmtpAccount, SmtpImportResult } from "@/lib/types";

const SECURITY_LABELS = { starttls: "STARTTLS", ssl: "SSL", none: "None" };

export function SendersView() {
  const isAdmin = useCan("admin");
  const queryClient = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["email-senders"],
    queryFn: () => get<SmtpAccount[]>("/email/senders"),
    enabled: isAdmin,
  });
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<SmtpImportResult | null>(null);
  const [editing, setEditing] = useState<SmtpAccount | null>(null);
  const [deleting, setDeleting] = useState<SmtpAccount | null>(null);
  const [testing, setTesting] = useState<string | null>(null);

  const importMut = useMutation({
    mutationFn: (f: File) => api<SmtpImportResult>("/email/senders/import", { method: "POST", body: formData(f) }),
    onSuccess: (res) => {
      setResult(res);
      setFile(null);
      queryClient.invalidateQueries({ queryKey: ["email-senders"] });
      toast.success(`${res.created} added, ${res.updated} updated${res.errors.length ? `, ${res.errors.length} row(s) skipped` : ""}`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  async function test(account: SmtpAccount) {
    setTesting(account.id);
    try {
      const res = await post<{ ok: boolean; error: string | null }>(`/email/senders/${account.id}/test`);
      if (res.ok) toast.success(`${account.from_email}: connected and signed in`);
      else toast.error(`${account.from_email}: ${res.error}`);
      queryClient.invalidateQueries({ queryKey: ["email-senders"] });
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setTesting(null);
    }
  }

  async function toggle(account: SmtpAccount) {
    try {
      await patch(`/email/senders/${account.id}`, { is_active: !account.is_active });
      queryClient.invalidateQueries({ queryKey: ["email-senders"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  if (!isAdmin) {
    return (
      <>
        <PageHeader title="Email senders" />
        <EmptyState icon={ShieldAlert} title="Admins only" description="Ask an administrator to add or change sender mailboxes." />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Email senders"
        description="SMTP mailboxes used to send email campaigns. Passwords are stored encrypted and never shown again."
        actions={
          <Button variant="outline" onClick={() => download("/email/senders/template")}>
            <Download /> Download Excel template
          </Button>
        }
      />
      <PageBody className="max-w-6xl">
        <Card>
          <CardHeader>
            <CardTitle>Import sender accounts</CardTitle>
            <CardDescription>
              Upload an Excel file with one row per mailbox: <span className="font-mono text-xs">Host, Port, Security, Username, Password, From Email, From Name, Daily Limit</span>.
              Uploading an account again (same host and username) updates it.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <SpreadsheetDrop file={file} onFile={setFile} disabled={importMut.isPending} />
            <div className="flex justify-end">
              <Button disabled={!file || importMut.isPending} onClick={() => file && importMut.mutate(file)}>
                {importMut.isPending ? <Loader2 className="animate-spin" /> : <Upload />} Import accounts
              </Button>
            </div>
            {result && result.errors.length > 0 && (
              <Alert variant="destructive">
                <AlertTitle>{result.errors.length} row(s) were not imported</AlertTitle>
                <AlertDescription>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">
                    {result.errors.slice(0, 20).map((e) => <li key={e.row}>Row {e.row}: {e.error}</li>)}
                    {result.errors.length > 20 && <li>…and {result.errors.length - 20} more</li>}
                  </ul>
                </AlertDescription>
              </Alert>
            )}
          </CardContent>
        </Card>

        <div className="overflow-hidden rounded-xl border bg-card">
          {isLoading ? (
            <TableSkeleton rows={3} cols={6} />
          ) : error ? (
            <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
          ) : !data?.length ? (
            <EmptyState icon={Server} title="No sender accounts yet" description="Download the template, fill in your SMTP details and import it above." />
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-4">Sender</TableHead>
                    <TableHead>Server</TableHead>
                    <TableHead>Sent (24 h)</TableHead>
                    <TableHead>Connection</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="pr-4 text-right"><span className="sr-only">Actions</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((a) => (
                    <TableRow key={a.id} className={a.is_active ? undefined : "opacity-60"}>
                      <TableCell className="pl-4">
                        <p className="font-medium">{a.label}</p>
                        <p className="text-xs text-muted-foreground">{a.from_name ? `${a.from_name} <${a.from_email}>` : a.from_email}</p>
                      </TableCell>
                      <TableCell>
                        <p className="font-mono text-xs">{a.host}:{a.port}</p>
                        <p className="text-xs text-muted-foreground">{SECURITY_LABELS[a.security]} · {a.username}</p>
                      </TableCell>
                      <TableCell className="tabular-nums">
                        {formatNumber(a.sent_last_24h)} <span className="text-muted-foreground">/ {formatNumber(a.daily_limit)}</span>
                      </TableCell>
                      <TableCell>
                        {a.last_test_ok === null ? (
                          <span className="text-xs text-muted-foreground">Not tested</span>
                        ) : a.last_test_ok ? (
                          <span className="flex items-center gap-1.5 text-xs text-emerald-700"><CheckCircle2 className="size-3.5" /> OK · {formatRelative(a.last_tested_at)}</span>
                        ) : (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <span className="flex max-w-[220px] items-center gap-1.5 text-xs text-red-700">
                                <XCircle className="size-3.5 shrink-0" /> <span className="truncate">{a.last_error}</span>
                              </span>
                            </TooltipTrigger>
                            <TooltipContent className="max-w-sm">{a.last_error}</TooltipContent>
                          </Tooltip>
                        )}
                      </TableCell>
                      <TableCell>{a.is_active ? <Badge variant="secondary">Active</Badge> : <Badge variant="outline">Disabled</Badge>}</TableCell>
                      <TableCell className="pr-4 text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="outline" size="sm" disabled={testing === a.id} onClick={() => test(a)}>
                            {testing === a.id && <Loader2 className="animate-spin" />} Test
                          </Button>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${a.label}`}><MoreHorizontal /></Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem onClick={() => setEditing(a)}>Edit</DropdownMenuItem>
                              <DropdownMenuItem onClick={() => toggle(a)}>{a.is_active ? "Disable" : "Enable"}</DropdownMenuItem>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem variant="destructive" onClick={() => setDeleting(a)}>Delete</DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </div>
      </PageBody>

      {editing && <EditSenderDialog account={editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Delete sender account?"
        description={<>Campaigns currently sending from <b>{deleting?.from_email}</b> will be paused. The stored password is erased.</>}
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          try {
            await del(`/email/senders/${deleting!.id}`);
            toast.success("Sender deleted");
            queryClient.invalidateQueries({ queryKey: ["email-senders"] });
          } catch (e) {
            toast.error(errorMessage(e));
          }
        }}
      />
    </>
  );
}

function EditSenderDialog({ account, onClose }: { account: SmtpAccount; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [label, setLabel] = useState(account.label);
  const [fromName, setFromName] = useState(account.from_name ?? "");
  const [replyTo, setReplyTo] = useState(account.reply_to ?? "");
  const [limit, setLimit] = useState(String(account.daily_limit));
  const [password, setPassword] = useState("");
  const save = useMutation({
    mutationFn: () =>
      patch(`/email/senders/${account.id}`, {
        label: label.trim() || undefined,
        from_name: fromName.trim() || null,
        reply_to: replyTo.trim() || null,
        daily_limit: Number(limit),
        ...(password ? { password } : {}),
      }),
    onSuccess: () => {
      toast.success("Sender updated");
      queryClient.invalidateQueries({ queryKey: ["email-senders"] });
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const limitValid = Number.isInteger(Number(limit)) && Number(limit) >= 1;

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit sender</DialogTitle>
          <DialogDescription>{account.from_email} · {account.host}:{account.port}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-2"><Label htmlFor="s-label">Label</Label><Input id="s-label" value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} /></div>
          <div className="grid gap-2"><Label htmlFor="s-name">From name</Label><Input id="s-name" value={fromName} maxLength={200} placeholder="e.g. Aisha from Talent Team" onChange={(e) => setFromName(e.target.value)} /></div>
          <div className="grid gap-2"><Label htmlFor="s-reply">Reply-to (optional)</Label><Input id="s-reply" type="email" value={replyTo} onChange={(e) => setReplyTo(e.target.value)} /></div>
          <div className="grid gap-2"><Label htmlFor="s-limit">Daily limit</Label><Input id="s-limit" type="number" min={1} value={limit} onChange={(e) => setLimit(e.target.value)} className="w-40" /></div>
          <div className="grid gap-2">
            <Label htmlFor="s-pass">New password</Label>
            <Input id="s-pass" type="password" autoComplete="new-password" value={password} placeholder="Leave empty to keep the current password" onChange={(e) => setPassword(e.target.value)} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={save.isPending || !limitValid} onClick={() => save.mutate()}>
            {save.isPending && <Loader2 className="animate-spin" />} Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
