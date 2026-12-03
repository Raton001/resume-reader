"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, LogOut, Sparkles } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { useAuth, useCan } from "@/components/auth-provider";
import { EmptyState, Pagination, PageBody, PageHeader } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage, get, patch, post } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { AuditEntry, Organization, Page } from "@/lib/types";
import { passwordSchema } from "@/lib/validation";

function useOrgMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => patch<Organization>("/organization", body),
    onSuccess: () => {
      toast.success("Settings saved");
      queryClient.invalidateQueries({ queryKey: ["organization"] });
      queryClient.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

function OrganizationTab({ org }: { org: Organization }) {
  const me = useAuth();
  const isAdmin = useCan("admin");
  const save = useOrgMutation();
  const [name, setName] = useState(org.name);
  const [region, setRegion] = useState(org.default_phone_region);
  const [ai, setAi] = useState(org.ai_extraction_enabled);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Organization</CardTitle>
        <CardDescription>Applies to everyone in {org.name}.</CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="org-name">Organization name</FieldLabel>
            <Input id="org-name" value={name} onChange={(e) => setName(e.target.value)} disabled={!isAdmin} maxLength={200} />
          </Field>
          <Field>
            <FieldLabel htmlFor="region">Default phone region</FieldLabel>
            <Input id="region" value={region} maxLength={2} className="w-24 uppercase" disabled={!isAdmin}
              onChange={(e) => setRegion(e.target.value.toUpperCase())} />
            <FieldDescription>ISO country code (e.g. MY, SG, GB) used for numbers written without a +country code.</FieldDescription>
          </Field>
          <Field orientation="horizontal">
            <Switch id="ai" checked={ai} onCheckedChange={setAi} disabled={!isAdmin} />
            <div>
              <FieldLabel htmlFor="ai" className="flex items-center gap-2">
                <Sparkles className="size-4 text-primary" /> AI-assisted extraction
                {me.ai_available ? <Badge variant="secondary">Provider configured</Badge> : <Badge variant="outline">No provider configured</Badge>}
              </FieldLabel>
              <FieldDescription>
                Used only when rule-based extraction is uncertain. AI suggestions are accepted only if they literally appear in the resume.
                {!me.ai_available && " Set AI_PROVIDER and an API key on the server to enable."}
              </FieldDescription>
            </div>
          </Field>
        </FieldGroup>
      </CardContent>
      {isAdmin && (
        <CardFooter className="justify-end">
          <Button disabled={save.isPending} onClick={() => save.mutate({ name, default_phone_region: region, ai_extraction_enabled: ai })}>
            {save.isPending && <Loader2 className="animate-spin" />} Save changes
          </Button>
        </CardFooter>
      )}
    </Card>
  );
}

function DataProtectionTab({ org }: { org: Organization }) {
  const isSuper = useCan("super_admin");
  const isAdmin = useCan("admin");
  const save = useOrgMutation();
  const [retention, setRetention] = useState(org.retention_days ? String(org.retention_days) : "");
  const [notice, setNotice] = useState(org.privacy_notice ?? "");
  return (
    <Card>
      <CardHeader>
        <CardTitle>Data protection</CardTitle>
        <CardDescription>Resumes contain personal data. Configure retention and the notice shown to uploaders (e.g. for Malaysia&apos;s PDPA).</CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="retention">Retention period (days)</FieldLabel>
            <Input id="retention" type="number" min={1} max={3650} className="w-40" placeholder="Keep indefinitely"
              value={retention} onChange={(e) => setRetention(e.target.value)} disabled={!isSuper} />
            <FieldDescription>
              Candidates, resume files and batches older than this are permanently deleted by a nightly job. Deleted records are purged after 30 days; exports expire automatically.
              {!isSuper && " Only a Super Admin can change this."}
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="notice">Privacy notice</FieldLabel>
            <Textarea id="notice" rows={6} value={notice} onChange={(e) => setNotice(e.target.value)} disabled={!isAdmin} maxLength={10000} />
            <FieldDescription>Shown on the upload page; uploaders must confirm they are authorised before uploading.</FieldDescription>
          </Field>
        </FieldGroup>
      </CardContent>
      {isAdmin && (
        <CardFooter className="justify-end">
          <Button disabled={save.isPending} onClick={() => {
            const body: Record<string, unknown> = { privacy_notice: notice };
            if (isSuper) Object.assign(body, retention ? { retention_days: Number(retention) } : { clear_retention: true });
            save.mutate(body);
          }}>
            {save.isPending && <Loader2 className="animate-spin" />} Save changes
          </Button>
        </CardFooter>
      )}
    </Card>
  );
}

const pwSchema = z.object({ current_password: z.string().min(1, "Required"), new_password: passwordSchema, confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { message: "Passwords do not match", path: ["confirm"] });

function AccountTab() {
  const me = useAuth();
  const form = useForm<z.infer<typeof pwSchema>>({ resolver: zodResolver(pwSchema), defaultValues: { current_password: "", new_password: "", confirm: "" } });
  const change = useMutation({
    mutationFn: (v: z.infer<typeof pwSchema>) => post<{ detail: string }>("/auth/change-password", { current_password: v.current_password, new_password: v.new_password }),
    onSuccess: (r) => { toast.success(r.detail); form.reset(); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const errs = form.formState.errors;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Change password</CardTitle>
          <CardDescription>Signed in as {me.user.email}. Other sessions are signed out after a change.</CardDescription>
        </CardHeader>
        <CardContent>
          <form id="pw" onSubmit={form.handleSubmit((v) => change.mutate(v))} noValidate>
            <FieldGroup>
              <Field data-invalid={!!errs.current_password}>
                <FieldLabel htmlFor="cur">Current password</FieldLabel>
                <Input id="cur" type="password" autoComplete="current-password" {...form.register("current_password")} />
                <FieldError errors={[errs.current_password]} />
              </Field>
              <Field data-invalid={!!errs.new_password}>
                <FieldLabel htmlFor="new">New password</FieldLabel>
                <Input id="new" type="password" autoComplete="new-password" {...form.register("new_password")} />
                <FieldError errors={[errs.new_password]} />
              </Field>
              <Field data-invalid={!!errs.confirm}>
                <FieldLabel htmlFor="conf">Confirm new password</FieldLabel>
                <Input id="conf" type="password" autoComplete="new-password" {...form.register("confirm")} />
                <FieldError errors={[errs.confirm]} />
              </Field>
            </FieldGroup>
          </form>
        </CardContent>
        <CardFooter className="justify-end">
          <Button type="submit" form="pw" disabled={change.isPending}>{change.isPending && <Loader2 className="animate-spin" />} Update password</Button>
        </CardFooter>
      </Card>
      <Card className="h-fit">
        <CardHeader>
          <CardTitle>Sessions</CardTitle>
          <CardDescription>Sign out everywhere if you suspect someone else has access to your account.</CardDescription>
        </CardHeader>
        <CardFooter>
          <Button variant="outline" onClick={async () => {
            try {
              await post("/auth/logout-all");
              // Full reload (not client navigation) so no cached personal data survives in memory.
              // eslint-disable-next-line @next/next/no-location-assign-relative-destination
              window.location.assign("/login");
            } catch (e) { toast.error(errorMessage(e)); }
          }}><LogOut /> Sign out of all sessions</Button>
        </CardFooter>
      </Card>
    </div>
  );
}

function AuditTab() {
  const [page, setPage] = useState(1);
  const [action, setAction] = useState("");
  const { data, isLoading } = useQuery({
    queryKey: ["audit", page, action],
    queryFn: () => get<Page<AuditEntry>>("/audit-logs", { page, page_size: 50, action }),
    placeholderData: keepPreviousData,
  });
  return (
    <Card className="gap-0 py-0">
      <CardHeader className="flex flex-row items-center justify-between border-b py-4">
        <div>
          <CardTitle>Audit log</CardTitle>
          <CardDescription>Sign-ins, uploads, views of resume text, downloads, edits, exports and admin changes.</CardDescription>
        </div>
        <Input placeholder="Filter action, e.g. export" className="w-56" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} />
      </CardHeader>
      {isLoading ? <TableSkeleton rows={6} cols={4} /> : !data?.items.length ? <EmptyState title="No audit events" /> : (
        <>
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">When</TableHead>
                  <TableHead>User</TableHead>
                  <TableHead>Action</TableHead>
                  <TableHead>Target</TableHead>
                  <TableHead className="pr-6">IP address</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((a) => (
                  <TableRow key={a.id}>
                    <TableCell className="whitespace-nowrap pl-6 text-muted-foreground">{formatDateTime(a.created_at)}</TableCell>
                    <TableCell>{a.user_email ?? "—"}</TableCell>
                    <TableCell><code className="rounded bg-muted px-1.5 py-0.5 text-xs">{a.action}</code></TableCell>
                    <TableCell className="max-w-[260px] truncate text-xs text-muted-foreground">
                      {a.entity_type ? `${a.entity_type} ${a.entity_id?.slice(0, 8) ?? ""}` : ""}
                      {a.details ? ` ${JSON.stringify(a.details)}` : ""}
                    </TableCell>
                    <TableCell className="pr-6 tabular-nums text-muted-foreground">{a.ip_address ?? "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <Pagination page={page} pageSize={50} total={data.total} onPageChange={setPage} />
        </>
      )}
    </Card>
  );
}

export function SettingsView() {
  const isSuper = useCan("super_admin");
  const { data: org } = useQuery({ queryKey: ["organization"], queryFn: () => get<Organization>("/organization") });
  const [tab, setTab] = useState("organization");
  return (
    <>
      <PageHeader title="Settings" description="Organization preferences, data protection and your account." />
      <PageBody className="max-w-5xl">
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="organization">Organization</TabsTrigger>
            <TabsTrigger value="privacy">Data protection</TabsTrigger>
            <TabsTrigger value="account">Account</TabsTrigger>
            {isSuper && <TabsTrigger value="audit">Audit log</TabsTrigger>}
          </TabsList>
          <TabsContent value="organization" className="mt-4">{org ? <OrganizationTab key={org.id + org.name} org={org} /> : <TableSkeleton rows={3} cols={1} />}</TabsContent>
          <TabsContent value="privacy" className="mt-4">{org ? <DataProtectionTab key={`${org.retention_days}`} org={org} /> : <TableSkeleton rows={3} cols={1} />}</TabsContent>
          <TabsContent value="account" className="mt-4"><AccountTab /></TabsContent>
          {isSuper && <TabsContent value="audit" className="mt-4"><AuditTab /></TabsContent>}
        </Tabs>
      </PageBody>
    </>
  );
}
