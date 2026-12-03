"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, MoreHorizontal, ShieldAlert, Trash2, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { useAuth, useCan } from "@/components/auth-provider";
import { ConfirmDialog, EmptyState, ErrorState, PageBody, PageHeader } from "@/components/common";
import { TableSkeleton } from "@/components/page-skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { del, errorMessage, get, patch, post } from "@/lib/api";
import { formatDate, formatRelative, ROLE_LABELS } from "@/lib/format";
import type { Member, Role } from "@/lib/types";
import { passwordSchema } from "@/lib/validation";

const createSchema = z.object({
  full_name: z.string().min(1, "Name is required").max(200),
  email: z.email("Enter a valid email address"),
  password: passwordSchema,
  role: z.enum(["recruiter", "admin", "super_admin"]),
});
type CreateValues = z.infer<typeof createSchema>;

function CreateUserDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const queryClient = useQueryClient();
  const isSuper = useCan("super_admin");
  const form = useForm<CreateValues>({
    resolver: zodResolver(createSchema),
    defaultValues: { full_name: "", email: "", password: "", role: "recruiter" },
  });
  const create = useMutation({
    mutationFn: (v: CreateValues) => post<Member>("/users", v),
    onSuccess: (u) => {
      toast.success(`${u.full_name} can now sign in`);
      queryClient.invalidateQueries({ queryKey: ["users"] });
      form.reset();
      onOpenChange(false);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const errs = form.formState.errors;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add team member</DialogTitle>
          <DialogDescription>Share the temporary password securely; they can change it under Settings.</DialogDescription>
        </DialogHeader>
        <form id="create-user" onSubmit={form.handleSubmit((v) => create.mutate(v))} noValidate>
          <FieldGroup>
            <Field data-invalid={!!errs.full_name}>
              <FieldLabel htmlFor="full_name">Full name</FieldLabel>
              <Input id="full_name" {...form.register("full_name")} aria-invalid={!!errs.full_name} />
              <FieldError errors={[errs.full_name]} />
            </Field>
            <Field data-invalid={!!errs.email}>
              <FieldLabel htmlFor="email">Email</FieldLabel>
              <Input id="email" type="email" {...form.register("email")} aria-invalid={!!errs.email} />
              <FieldError errors={[errs.email]} />
            </Field>
            <Field data-invalid={!!errs.password}>
              <FieldLabel htmlFor="password">Temporary password</FieldLabel>
              <Input id="password" type="password" autoComplete="new-password" {...form.register("password")} aria-invalid={!!errs.password} />
              <FieldError errors={[errs.password]} />
            </Field>
            <Field>
              <FieldLabel>Role</FieldLabel>
              <Controller control={form.control} name="role" render={({ field }) => (
                <Select value={field.value} onValueChange={field.onChange}>
                  <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="recruiter">Recruiter — upload, review, edit, export</SelectItem>
                    <SelectItem value="admin">Admin — plus delete, users, settings</SelectItem>
                    {isSuper && <SelectItem value="super_admin">Super Admin — plus retention & audit log</SelectItem>}
                  </SelectContent>
                </Select>
              )} />
              <FieldDescription>All roles only ever see data from this organization.</FieldDescription>
            </Field>
          </FieldGroup>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" form="create-user" disabled={create.isPending}>
            {create.isPending && <Loader2 className="animate-spin" />} Add user
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function UsersView() {
  const me = useAuth();
  const isSuper = useCan("super_admin");
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<Member | null>(null);
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["users"], queryFn: () => get<Member[]>("/users") });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Partial<{ role: Role; is_active: boolean }> }) => patch<Member>(`/users/${id}`, body),
    onSuccess: () => { toast.success("User updated"); queryClient.invalidateQueries({ queryKey: ["users"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });

  if (me.role === "recruiter") {
    return (<><PageHeader title="User management" /><EmptyState icon={ShieldAlert} title="Admins only" description="Ask an administrator to manage team members." /></>);
  }
  const canManage = (m: Member) => m.id !== me.user.id && (isSuper || m.role !== "super_admin");

  return (
    <>
      <PageHeader
        title="User management"
        description={`Team members of ${me.organization.name} and their access level.`}
        actions={<Button onClick={() => setCreating(true)}><UserPlus /> Add user</Button>}
      />
      <PageBody>
        <div className="overflow-hidden rounded-xl border bg-card">
          {isLoading ? <TableSkeleton rows={4} cols={5} /> : error ? <ErrorState message={errorMessage(error)} onRetry={() => refetch()} /> : !data?.length ? (
            <EmptyState icon={Users} title="No users" />
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-4">User</TableHead>
                    <TableHead>Role</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Last sign-in</TableHead>
                    <TableHead>Added</TableHead>
                    <TableHead className="w-12 pr-4"><span className="sr-only">Actions</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((u) => (
                    <TableRow key={u.id}>
                      <TableCell className="pl-4">
                        <p className="font-medium">{u.full_name}{u.id === me.user.id && <span className="ml-1.5 text-xs text-muted-foreground">(you)</span>}</p>
                        <p className="text-xs text-muted-foreground">{u.email}</p>
                      </TableCell>
                      <TableCell><Badge variant={u.role === "recruiter" ? "secondary" : "default"}>{ROLE_LABELS[u.role]}</Badge></TableCell>
                      <TableCell>{u.is_active ? <Badge variant="outline" className="text-emerald-700">Active</Badge> : <Badge variant="outline" className="text-muted-foreground">Disabled</Badge>}</TableCell>
                      <TableCell className="text-muted-foreground">{formatRelative(u.last_login_at)}</TableCell>
                      <TableCell className="text-muted-foreground">{formatDate(u.created_at)}</TableCell>
                      <TableCell className="pr-4">
                        {canManage(u) && (
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label="Manage user"><MoreHorizontal /></Button></DropdownMenuTrigger>
                            <DropdownMenuContent align="end" className="w-52">
                              <DropdownMenuLabel>Role</DropdownMenuLabel>
                              <DropdownMenuRadioGroup value={u.role} onValueChange={(v) => update.mutate({ id: u.id, body: { role: v as Role } })}>
                                <DropdownMenuRadioItem value="recruiter">Recruiter</DropdownMenuRadioItem>
                                <DropdownMenuRadioItem value="admin">Admin</DropdownMenuRadioItem>
                                {isSuper && <DropdownMenuRadioItem value="super_admin">Super Admin</DropdownMenuRadioItem>}
                              </DropdownMenuRadioGroup>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem onClick={() => update.mutate({ id: u.id, body: { is_active: !u.is_active } })}>
                                {u.is_active ? "Disable account" : "Enable account"}
                              </DropdownMenuItem>
                              <DropdownMenuItem variant="destructive" onClick={() => setDeleting(u)}><Trash2 /> Delete user</DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </div>
      </PageBody>
      <CreateUserDialog open={creating} onOpenChange={setCreating} />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete ${deleting?.full_name}?`}
        description="Their sessions are revoked and their personal details are removed. Candidates they uploaded are kept."
        confirmLabel="Delete user"
        destructive
        onConfirm={async () => {
          try {
            await del(`/users/${deleting!.id}`);
            toast.success("User deleted");
            queryClient.invalidateQueries({ queryKey: ["users"] });
          } catch (e) {
            toast.error(errorMessage(e));
          }
        }}
      />
    </>
  );
}
