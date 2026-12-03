"use client";

import { useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { createContext, useContext } from "react";

import { get } from "@/lib/api";
import { hasRole } from "@/lib/format";
import type { Me, Role } from "@/lib/types";

const AuthContext = createContext<Me | null>(null);

export function useMeQuery() {
  return useQuery({ queryKey: ["me"], queryFn: () => get<Me>("/auth/me"), staleTime: 60_000, retry: false });
}

/** Blocks rendering of the app shell until the session is confirmed (401s redirect to /login). */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const { data, isError } = useMeQuery();
  if (!data) {
    return (
      <div className="flex min-h-svh items-center justify-center text-muted-foreground">
        {isError ? (
          <p className="text-sm">Your session has ended. Redirecting to sign in…</p>
        ) : (
          <Loader2 className="size-6 animate-spin" aria-label="Loading" />
        )}
      </div>
    );
  }
  return <AuthContext.Provider value={data}>{children}</AuthContext.Provider>;
}

export function useAuth(): Me {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthGate>");
  return ctx;
}

export function useCan(min: Role): boolean {
  return hasRole(useAuth().role, min);
}
