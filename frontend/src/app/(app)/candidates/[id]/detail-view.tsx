"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, FileText, Info, Mail, MapPin, Pencil, Phone, Trash2, User } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { useCan } from "@/components/auth-provider";
import { EditCandidateDialog } from "@/components/candidate-dialogs";
import {
  ConfidenceBadge,
  ConfirmDialog,
  ErrorState,
  FileTypeBadge,
  PageBody,
  PageHeader,
  StatusBadge,
} from "@/components/common";
import { PageSkeleton } from "@/components/page-skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { del, download, errorMessage, get } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { CandidateDetail } from "@/lib/types";

export function CandidateDetailView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const canDelete = useCan("admin");
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [showText, setShowText] = useState(false);
  const { data: c, isLoading, error, refetch } = useQuery({
    queryKey: ["candidate", id],
    queryFn: () => get<CandidateDetail>(`/candidates/${id}`),
  });
  const text = useQuery({
    queryKey: ["candidate-text", id],
    queryFn: () => get<{ text: string | null }>(`/candidates/${id}/text`),
    enabled: showText,
    staleTime: Infinity,
  });

  if (isLoading) return <PageSkeleton />;
  if (error || !c)
    return (
      <>
        <PageHeader title="Candidate" />
        <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />
      </>
    );

  const fields = [
    { key: "full_name" as const, label: "Full name", icon: User, value: c.full_name },
    { key: "email" as const, label: "Email address", icon: Mail, value: c.email },
    { key: "phone" as const, label: "Contact number", icon: Phone, value: c.phone, extra: c.phone_country_code ? `Country code ${c.phone_country_code}` : undefined },
    { key: "location" as const, label: "Location", icon: MapPin, value: c.location },
  ];

  return (
    <>
      <PageHeader
        title={c.full_name ?? "Unnamed candidate"}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={c.status} />
            <span>Extracted {formatDateTime(c.created_at)} · method: {c.extraction_method}</span>
          </span>
        }
        actions={
          <>
            <Button variant="ghost" asChild><Link href="/candidates"><ArrowLeft /> Back</Link></Button>
            <Button variant="outline" onClick={() => download(`/candidates/${c.id}/resume`)}><Download /> Resume</Button>
            <Button variant="outline" onClick={() => setEditing(true)}><Pencil /> Edit</Button>
            {canDelete && (
              <Button variant="outline" className="text-destructive" onClick={() => setDeleting(true)}><Trash2 /> Delete</Button>
            )}
          </>
        }
      />
      <PageBody>
        {c.status === "needs_review" && c.review_notes?.length ? (
          <Alert className="border-amber-200 bg-amber-50 text-amber-900">
            <Info />
            <AlertTitle>Needs review</AlertTitle>
            <AlertDescription className="text-amber-900/80">
              <ul className="list-disc pl-4">{c.review_notes.map((n) => <li key={n}>{n}</li>)}</ul>
            </AlertDescription>
          </Alert>
        ) : null}
        {c.duplicate_count > 0 && (
          <Alert>
            <Info />
            <AlertTitle>Possible duplicate</AlertTitle>
            <AlertDescription>
              This candidate shares an email or phone number with another record. <Link href="/duplicates" className="font-medium text-primary underline">Review duplicates</Link>
            </AlertDescription>
          </Alert>
        )}

        <div className="grid gap-6 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Extracted information</CardTitle>
              <CardDescription>
                Overall confidence <ConfidenceBadge value={c.extraction_confidence} compact />. Formats are validated; contact details are not verified.
              </CardDescription>
            </CardHeader>
            <CardContent className="divide-y">
              {fields.map((f) => (
                <div key={f.key} className="flex items-center gap-4 py-3 first:pt-0 last:pb-0">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"><f.icon className="size-4" /></span>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs text-muted-foreground">{f.label}</p>
                    <p className="truncate font-medium">{f.value ?? <span className="font-normal italic text-muted-foreground">Not found</span>}</p>
                    {f.extra && <p className="text-xs text-muted-foreground">{f.extra}</p>}
                  </div>
                  <ConfidenceBadge value={f.value ? c.field_confidence[f.key] ?? null : null} />
                </div>
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Source resumes</CardTitle>
              <CardDescription>{c.sources.length > 1 ? "Merged from multiple resumes — all are preserved." : "Original uploaded file"}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {c.sources.map((s) => (
                <div key={s.id} className="flex items-center gap-3 rounded-lg border p-3">
                  <FileText className="size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium" title={s.original_filename}>{s.original_filename}</p>
                    <p className="flex items-center gap-1.5 truncate text-xs text-muted-foreground" title={s.archive_path ?? undefined}>
                      <FileTypeBadge type={s.file_type} />{s.is_primary ? "Primary" : "Merged"} · {formatDateTime(s.created_at)}
                    </p>
                  </div>
                  <Button variant="ghost" size="icon-sm" aria-label={`Download ${s.original_filename}`}
                    onClick={() => download(`/candidates/${c.id}/resume?file_id=${s.id}`)}>
                    <Download />
                  </Button>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle>Extracted resume text</CardTitle>
              <CardDescription>Normalized plain text used for extraction. Viewing is recorded in the audit log.</CardDescription>
            </div>
            <Button variant="outline" size="sm" onClick={() => setShowText((v) => !v)}>{showText ? "Hide text" : "Show text"}</Button>
          </CardHeader>
          {showText && (
            <CardContent>
              {text.isLoading ? (
                <div className="space-y-2">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-4 w-full" />)}</div>
              ) : (
                <pre className="max-h-[560px] overflow-auto whitespace-pre-wrap rounded-lg bg-muted/50 p-4 font-mono text-xs leading-relaxed">
                  {text.data?.text ?? "No text available."}
                </pre>
              )}
            </CardContent>
          )}
        </Card>
      </PageBody>

      <EditCandidateDialog candidate={c} open={editing} onOpenChange={setEditing} />
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Delete this candidate?"
        description="The record is hidden immediately and permanently purged, including resume files, after 30 days."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          try {
            await del(`/candidates/${c.id}`);
            toast.success("Candidate deleted");
            queryClient.invalidateQueries({ queryKey: ["candidates"] });
            router.replace("/candidates");
          } catch (e) {
            toast.error(errorMessage(e));
          }
        }}
      />
    </>
  );
}
