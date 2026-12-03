"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Loader2 } from "lucide-react";
import { useEffect } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { download, errorMessage, post, put } from "@/lib/api";
import type { Candidate, CandidateFilters, ExportRecord, ExportScope } from "@/lib/types";

// --------------------------------------------------------------------------- edit
const editSchema = z.object({
  full_name: z.string().max(200),
  email: z.union([z.literal(""), z.email("Enter a valid email address")]),
  phone: z.string().max(50).refine((v) => v === "" || /^[+()\d\s\-.]{6,}$/.test(v), "Enter a valid phone number"),
  location: z.string().max(300),
  reviewed: z.boolean(),
});
type EditValues = z.infer<typeof editSchema>;

export function EditCandidateDialog({
  candidate,
  open,
  onOpenChange,
}: {
  candidate: Candidate | null;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const form = useForm<EditValues>({ resolver: zodResolver(editSchema) });
  useEffect(() => {
    if (candidate)
      form.reset({
        full_name: candidate.full_name ?? "",
        email: candidate.email ?? "",
        phone: candidate.phone ?? "",
        location: candidate.location ?? "",
        reviewed: candidate.status === "completed",
      });
  }, [candidate, form]);

  const mutation = useMutation({
    mutationFn: (v: EditValues) =>
      put<Candidate>(`/candidates/${candidate!.id}`, {
        full_name: v.full_name,
        email: v.email,
        phone: v.phone,
        location: v.location,
        status: v.reviewed ? "completed" : "needs_review",
      }),
    onSuccess: () => {
      toast.success("Candidate updated");
      queryClient.invalidateQueries({ queryKey: ["candidates"] });
      queryClient.invalidateQueries({ queryKey: ["candidate", candidate!.id] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      onOpenChange(false);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const errs = form.formState.errors;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit candidate</DialogTitle>
          <DialogDescription>
            Corrected fields are marked as manually confirmed. Email and phone are checked for valid format only — this does not verify them.
          </DialogDescription>
        </DialogHeader>
        <form id="edit-candidate" onSubmit={form.handleSubmit((v) => mutation.mutate(v))} noValidate>
          <FieldGroup>
            <Field data-invalid={!!errs.full_name}>
              <FieldLabel htmlFor="full_name">Full name</FieldLabel>
              <Input id="full_name" {...form.register("full_name")} />
              <FieldError errors={[errs.full_name]} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field data-invalid={!!errs.email}>
                <FieldLabel htmlFor="email">Email</FieldLabel>
                <Input id="email" type="email" {...form.register("email")} aria-invalid={!!errs.email} />
                <FieldError errors={[errs.email]} />
              </Field>
              <Field data-invalid={!!errs.phone}>
                <FieldLabel htmlFor="phone">Contact number</FieldLabel>
                <Input id="phone" placeholder="+60 12-345 6789" {...form.register("phone")} aria-invalid={!!errs.phone} />
                <FieldError errors={[errs.phone]} />
              </Field>
            </div>
            <Field>
              <FieldLabel htmlFor="location">Location</FieldLabel>
              <Input id="location" {...form.register("location")} />
              <FieldDescription>Numbers without a country code use your organization&apos;s default region.</FieldDescription>
            </Field>
            <Field orientation="horizontal">
              <Controller control={form.control} name="reviewed" render={({ field }) => (
                <Switch id="reviewed" checked={field.value} onCheckedChange={field.onChange} />
              )} />
              <FieldLabel htmlFor="reviewed" className="font-normal">Mark as reviewed (status: Completed)</FieldLabel>
            </Field>
          </FieldGroup>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" form="edit-candidate" disabled={mutation.isPending}>
            {mutation.isPending && <Loader2 className="animate-spin" />} Save changes
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// --------------------------------------------------------------------------- export
export function useExport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { scope: ExportScope; candidate_ids?: string[]; filters?: CandidateFilters; batch_id?: string }) =>
      post<ExportRecord>("/exports/excel", body),
    onSuccess: (exp) => {
      toast.success(`Exported ${exp.row_count} candidate(s) to ${exp.filename}`);
      download(`/exports/${exp.id}/download`);
      queryClient.invalidateQueries({ queryKey: ["exports"] });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function ExportMenu({
  filters,
  selectedIds,
  hasFilters,
}: {
  filters: CandidateFilters;
  selectedIds: string[];
  hasFilters: boolean;
}) {
  const exp = useExport();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button disabled={exp.isPending}>
          {exp.isPending ? <Loader2 className="animate-spin" /> : <FileSpreadsheet />} Export to Excel
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuLabel>Export candidates (.xlsx)</DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => exp.mutate({ scope: "all" })}>All candidates</DropdownMenuItem>
        <DropdownMenuItem disabled={!hasFilters} onClick={() => exp.mutate({ scope: "filtered", filters })}>
          Current filtered results
        </DropdownMenuItem>
        <DropdownMenuItem disabled={!selectedIds.length} onClick={() => exp.mutate({ scope: "selected", candidate_ids: selectedIds })}>
          Selected ({selectedIds.length})
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => exp.mutate({ scope: "completed" })}>Successfully processed only</DropdownMenuItem>
        <DropdownMenuItem onClick={() => exp.mutate({ scope: "needs_review" })}>Requiring review only</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
