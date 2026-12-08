"use client";

import { FileSpreadsheet, X } from "lucide-react";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { formatBytes } from "@/lib/format";
import { cn } from "@/lib/utils";

const ACCEPT = [".xlsx", ".csv"];
const MAX_MB = 10;

/** Drag & drop / click-to-browse picker for a single .xlsx or .csv file. */
export function SpreadsheetDrop({
  file,
  onFile,
  disabled,
  hint,
}: {
  file: File | null;
  onFile: (file: File | null) => void;
  disabled?: boolean;
  hint?: React.ReactNode;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function pick(list: FileList | null) {
    const f = list?.[0];
    if (!f) return;
    const ext = f.name.includes(".") ? `.${f.name.split(".").pop()!.toLowerCase()}` : "";
    if (!ACCEPT.includes(ext)) {
      setError(ext === ".xls" ? "Old .xls files are not supported — save it as .xlsx in Excel." : "Choose an .xlsx or .csv file.");
      return;
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setError(`The file is larger than ${MAX_MB} MB.`);
      return;
    }
    setError(null);
    onFile(f);
  }

  if (file) {
    return (
      <div className="flex items-center gap-3 rounded-lg border bg-card px-4 py-3">
        <FileSpreadsheet className="size-5 shrink-0 text-emerald-600" />
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{file.name}</span>
        <span className="text-xs tabular-nums text-muted-foreground">{formatBytes(file.size)}</span>
        <Button variant="ghost" size="icon-xs" aria-label="Remove file" disabled={disabled} onClick={() => onFile(null)}>
          <X />
        </Button>
      </div>
    );
  }

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        aria-label="Choose a spreadsheet"
        onClick={() => !disabled && inputRef.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && !disabled && inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); if (!disabled) pick(e.dataTransfer.files); }}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed bg-card px-6 py-8 text-center transition-colors",
          dragging ? "border-primary bg-accent" : "border-border hover:border-primary/50 hover:bg-accent/40",
          disabled && "pointer-events-none opacity-60",
        )}
      >
        <FileSpreadsheet className="size-8 text-emerald-600" />
        <p className="mt-3 text-sm font-medium">Drop an Excel file here or click to browse</p>
        <p className="mt-1 text-xs text-muted-foreground">{hint ?? `.xlsx or .csv, up to ${MAX_MB} MB`}</p>
        <input
          ref={inputRef}
          type="file"
          hidden
          accept={[...ACCEPT, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "text/csv"].join(",")}
          onChange={(e) => { pick(e.target.files); e.target.value = ""; }}
        />
      </div>
      {error && <p className="mt-2 text-xs font-medium text-red-600">{error}</p>}
    </div>
  );
}

export function formData(file: File, extra: Record<string, string> = {}): FormData {
  const form = new FormData();
  form.append("file", file, file.name);
  for (const [k, v] of Object.entries(extra)) if (v) form.append(k, v);
  return form;
}
