"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  CloudUpload,
  FileArchive,
  FileText,
  Loader2,
  ShieldCheck,
  Trash2,
  UsersRound,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { BatchFiles, BatchSummary, useBatchStatus } from "@/components/batch-progress";
import { PageBody, PageHeader } from "@/components/common";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { errorMessage, get, uploadWithProgress } from "@/lib/api";
import { formatBytes, formatNumber } from "@/lib/format";
import type { Organization, UploadResult } from "@/lib/types";
import { cn } from "@/lib/utils";

const RESUME_EXT = ["pdf", "doc", "docx", "txt"];
const ARCHIVE_EXT = ["zip", "rar"];
const MAX_RESUME_MB = 20;
const MAX_ARCHIVE_MB = 200;
const CHUNK_FILES = 20;
const CHUNK_BYTES = 40 * 1024 * 1024;

type Item = { id: string; file: File; ext: string; error?: string };
const ext = (name: string) => (name.includes(".") ? name.split(".").pop()!.toLowerCase() : "");

function validate(file: File): string | undefined {
  const e = ext(file.name);
  if (![...RESUME_EXT, ...ARCHIVE_EXT].includes(e)) return "Unsupported file type";
  const limit = (ARCHIVE_EXT.includes(e) ? MAX_ARCHIVE_MB : MAX_RESUME_MB) * 1024 * 1024;
  if (file.size > limit) return `Larger than ${ARCHIVE_EXT.includes(e) ? MAX_ARCHIVE_MB : MAX_RESUME_MB} MB`;
  if (file.size === 0) return "Empty file";
}

/** Archives go alone; resumes are grouped into requests of <= 20 files / 40 MB. */
function chunk(items: Item[]): Item[][] {
  const out: Item[][] = [];
  let cur: Item[] = [];
  let bytes = 0;
  for (const it of items) {
    if (ARCHIVE_EXT.includes(it.ext)) {
      out.push([it]);
      continue;
    }
    if (cur.length >= CHUNK_FILES || bytes + it.file.size > CHUNK_BYTES) {
      out.push(cur);
      cur = [];
      bytes = 0;
    }
    cur.push(it);
    bytes += it.file.size;
  }
  if (cur.length) out.push(cur);
  return out;
}

export function UploadView() {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [dragging, setDragging] = useState(false);
  const [batchName, setBatchName] = useState("");
  const [consent, setConsent] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [batchId, setBatchId] = useState<string | null>(null);
  const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([]);
  const { data: org } = useQuery({ queryKey: ["organization"], queryFn: () => get<Organization>("/organization") });

  const valid = items.filter((i) => !i.error);
  const totalBytes = valid.reduce((s, i) => s + i.file.size, 0);
  const archives = valid.filter((i) => ARCHIVE_EXT.includes(i.ext)).length;

  function addFiles(list: FileList | File[]) {
    const next = Array.from(list).map((file) => ({
      id: `${file.name}-${file.size}-${file.lastModified}-${Math.random()}`,
      file,
      ext: ext(file.name),
      error: validate(file),
    }));
    setItems((prev) => {
      const seen = new Set(prev.map((p) => `${p.file.name}:${p.file.size}`));
      return [...prev, ...next.filter((n) => !seen.has(`${n.file.name}:${n.file.size}`))];
    });
  }

  async function startUpload() {
    if (!valid.length || !consent) return;
    setUploading(true);
    setRejected([]);
    setProgress(0);
    const controller = new AbortController();
    abortRef.current = controller;
    const groups = chunk(valid);
    let doneBytes = 0;
    let currentBatch: string | null = null;
    const allRejected: { filename: string; reason: string }[] = [];
    try {
      for (const group of groups) {
        const form = new FormData();
        group.forEach((g) => form.append("files", g.file, g.file.name));
        if (currentBatch) form.append("batch_id", currentBatch);
        else {
          form.append("consent", "true");
          if (batchName.trim()) form.append("batch_name", batchName.trim());
        }
        const groupBytes = group.reduce((s, g) => s + g.file.size, 0);
        const res = await uploadWithProgress<UploadResult>(
          "/uploads",
          form,
          (loaded, total) => setProgress(((doneBytes + (loaded / total) * groupBytes) / totalBytes) * 100),
          controller.signal,
        );
        doneBytes += groupBytes;
        if (!currentBatch) {
          currentBatch = res.batch.id;
          setBatchId(res.batch.id);
        }
        allRejected.push(...res.rejected);
        queryClient.invalidateQueries({ queryKey: ["batch", currentBatch] });
      }
      setProgress(100);
      setRejected(allRejected);
      toast.success(`Uploaded ${formatNumber(valid.length)} file(s). Processing in the background.`);
      setItems([]);
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setUploading(false);
      abortRef.current = null;
    }
  }

  function reset() {
    setBatchId(null);
    setItems([]);
    setRejected([]);
    setBatchName("");
    setProgress(0);
  }

  return (
    <>
      <PageHeader
        title="Upload resumes"
        description="Drop individual resumes or ZIP/RAR archives. Archives are extracted automatically — nested archives included."
      />
      <PageBody className="max-w-6xl">
        {batchId ? (
          <ActiveBatch batchId={batchId} rejected={rejected} uploading={uploading} uploadProgress={progress} onNew={reset} />
        ) : (
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-4 lg:col-span-2">
              <div
                role="button"
                tabIndex={0}
                aria-label="Choose files to upload"
                onClick={() => inputRef.current?.click()}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
                onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}
                className={cn(
                  "flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed bg-card px-6 py-14 text-center transition-colors",
                  dragging ? "border-primary bg-accent" : "border-border hover:border-primary/50 hover:bg-accent/40",
                )}
              >
                <div className="flex size-14 items-center justify-center rounded-full bg-accent text-primary">
                  <CloudUpload className="size-7" />
                </div>
                <p className="mt-4 text-base font-medium">Drag & drop resumes or archives here</p>
                <p className="mt-1 text-sm text-muted-foreground">or click to browse — select hundreds of files at once</p>
                <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                  {[...RESUME_EXT, ...ARCHIVE_EXT].map((e) => (
                    <span key={e} className="rounded-md bg-muted px-2 py-0.5 font-mono text-xs uppercase text-muted-foreground">.{e}</span>
                  ))}
                </div>
                <p className="mt-3 text-xs text-muted-foreground">Up to {MAX_RESUME_MB} MB per resume · {MAX_ARCHIVE_MB} MB per archive</p>
                <input
                  ref={inputRef}
                  type="file"
                  multiple
                  hidden
                  accept={[...RESUME_EXT, ...ARCHIVE_EXT].map((e) => `.${e}`).join(",")}
                  onChange={(e) => { if (e.target.files) addFiles(e.target.files); e.target.value = ""; }}
                />
              </div>

              {items.length > 0 && (
                <Card className="gap-0 py-0">
                  <div className="flex items-center justify-between border-b px-4 py-3">
                    <p className="text-sm font-medium">
                      {formatNumber(valid.length)} file(s) ready · {formatBytes(totalBytes)}
                      {archives > 0 && <span className="text-muted-foreground"> · {archives} archive(s)</span>}
                    </p>
                    <Button variant="ghost" size="sm" onClick={() => setItems([])} disabled={uploading}>
                      <Trash2 /> Clear all
                    </Button>
                  </div>
                  <ul className="max-h-[340px] divide-y overflow-y-auto">
                    {items.map((it) => (
                      <li key={it.id} className="flex items-center gap-3 px-4 py-2.5">
                        {ARCHIVE_EXT.includes(it.ext) ? (
                          <FileArchive className="size-4 shrink-0 text-violet-600" />
                        ) : (
                          <FileText className="size-4 shrink-0 text-muted-foreground" />
                        )}
                        <span className="min-w-0 flex-1 truncate text-sm">{it.file.name}</span>
                        {it.error ? (
                          <span className="text-xs font-medium text-red-600">{it.error}</span>
                        ) : (
                          <span className="text-xs tabular-nums text-muted-foreground">{formatBytes(it.file.size)}</span>
                        )}
                        <Button variant="ghost" size="icon-xs" aria-label={`Remove ${it.file.name}`} disabled={uploading}
                          onClick={() => setItems((p) => p.filter((x) => x.id !== it.id))}>
                          <X />
                        </Button>
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
            </div>

            <div className="space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle>Batch details</CardTitle>
                  <CardDescription>Group this upload so you can track and export it later.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-5">
                  <div className="space-y-2">
                    <Label htmlFor="batch-name">Batch name (optional)</Label>
                    <Input id="batch-name" placeholder="e.g. January graduate intake" value={batchName} maxLength={200}
                      onChange={(e) => setBatchName(e.target.value)} disabled={uploading} />
                  </div>
                  <div className="rounded-lg border bg-muted/40 p-3">
                    <p className="flex items-center gap-1.5 text-xs font-semibold"><ShieldCheck className="size-3.5 text-primary" /> Personal data notice</p>
                    <p className="mt-1.5 max-h-28 overflow-y-auto text-xs leading-relaxed text-muted-foreground">
                      {org?.privacy_notice ?? "Loading privacy notice…"}
                    </p>
                  </div>
                  <label className="flex items-start gap-3 text-sm">
                    <Checkbox checked={consent} onCheckedChange={(v) => setConsent(v === true)} className="mt-0.5" disabled={uploading} />
                    <span>I confirm I am authorised to process the personal data in these resumes for recruitment purposes.</span>
                  </label>
                  {uploading && (
                    <div className="space-y-1.5">
                      <div className="flex justify-between text-xs text-muted-foreground"><span>Uploading…</span><span className="tabular-nums">{Math.round(progress)}%</span></div>
                      <Progress value={progress} />
                    </div>
                  )}
                  <div className="flex gap-2">
                    <Button className="flex-1" size="lg" disabled={!valid.length || !consent || uploading} onClick={startUpload}>
                      {uploading ? <Loader2 className="animate-spin" /> : <CloudUpload />}
                      {uploading ? "Uploading" : `Upload ${valid.length ? formatNumber(valid.length) : ""} file(s)`}
                    </Button>
                    {uploading && (
                      <Button variant="outline" size="lg" onClick={() => abortRef.current?.abort()}>Stop</Button>
                    )}
                  </div>
                </CardContent>
              </Card>
              <Card>
                <CardContent className="space-y-2 text-xs text-muted-foreground">
                  <p className="font-medium text-foreground">How it works</p>
                  <p>1. Files are validated by extension and actual content; unsupported files are skipped.</p>
                  <p>2. Archives are safely extracted in the background (path-traversal and zip-bomb protected).</p>
                  <p>3. Name, email and phone are extracted; low-confidence results are flagged for review.</p>
                </CardContent>
              </Card>
            </div>
          </div>
        )}
      </PageBody>
    </>
  );
}

function ActiveBatch({
  batchId,
  rejected,
  uploading,
  uploadProgress,
  onNew,
}: {
  batchId: string;
  rejected: { filename: string; reason: string }[];
  uploading: boolean;
  uploadProgress: number;
  onNew: () => void;
}) {
  const { data: batch } = useBatchStatus(batchId);
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            {batch?.status === "completed" && <CheckCircle2 className="size-5 text-emerald-600" />}
            {batch?.name ?? "Upload"}
          </CardTitle>
          <CardDescription>
            {uploading ? `Uploading files… ${Math.round(uploadProgress)}%` : "You can leave this page — processing continues in the background."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {uploading && <Progress value={uploadProgress} aria-label="Upload progress" />}
          {batch && <BatchSummary batch={batch} />}
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="outline">
              <Link href={`/candidates?batch_id=${batchId}`}><UsersRound /> View candidates</Link>
            </Button>
            <Button asChild variant="outline">
              <Link href={`/uploads/${batchId}`}>Open batch details</Link>
            </Button>
            <Button onClick={onNew} disabled={uploading}><CloudUpload /> Upload more</Button>
          </div>
        </CardContent>
      </Card>
      {rejected.length > 0 && (
        <Alert variant="destructive">
          <AlertTitle>{rejected.length} file(s) were rejected</AlertTitle>
          <AlertDescription>
            <ul className="mt-1 list-disc space-y-0.5 pl-4">
              {rejected.slice(0, 20).map((r, i) => <li key={i}><span className="font-medium">{r.filename}</span>: {r.reason}</li>)}
              {rejected.length > 20 && <li>…and {rejected.length - 20} more</li>}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      {batch && <BatchFiles batch={batch} />}
    </div>
  );
}
