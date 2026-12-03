"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { errorMessage, post } from "@/lib/api";
import { passwordSchema } from "@/lib/validation";

const schema = z
  .object({ password: passwordSchema, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { message: "Passwords do not match", path: ["confirm"] });

export function ResetPasswordForm() {
  const token = useSearchParams().get("token") ?? "";
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema), defaultValues: { password: "", confirm: "" } });

  if (!token) {
    return (
      <Alert variant="destructive">
        <AlertDescription>
          This reset link is incomplete. <Link href="/forgot-password" className="underline">Request a new one</Link>.
        </AlertDescription>
      </Alert>
    );
  }

  async function onSubmit(values: z.infer<typeof schema>) {
    setError(null);
    try {
      const res = await post<{ detail: string }>("/auth/reset-password", { token, password: values.password });
      toast.success(res.detail);
      router.replace("/login");
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const errs = form.formState.errors;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Choose a new password</h1>
        <p className="mt-1 text-sm text-muted-foreground">All existing sessions will be signed out.</p>
      </div>
      <form onSubmit={form.handleSubmit(onSubmit)} noValidate>
        <FieldGroup>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <Field data-invalid={!!errs.password}>
            <FieldLabel htmlFor="password">New password</FieldLabel>
            <Input id="password" type="password" autoComplete="new-password" {...form.register("password")} aria-invalid={!!errs.password} />
            <FieldDescription>At least 10 characters with three of: lowercase, uppercase, digit, symbol.</FieldDescription>
            <FieldError errors={[errs.password]} />
          </Field>
          <Field data-invalid={!!errs.confirm}>
            <FieldLabel htmlFor="confirm">Confirm password</FieldLabel>
            <Input id="confirm" type="password" autoComplete="new-password" {...form.register("confirm")} aria-invalid={!!errs.confirm} />
            <FieldError errors={[errs.confirm]} />
          </Field>
          <Button type="submit" size="lg" disabled={form.formState.isSubmitting}>
            {form.formState.isSubmitting && <Loader2 className="animate-spin" />}
            Reset password
          </Button>
        </FieldGroup>
      </form>
    </div>
  );
}
