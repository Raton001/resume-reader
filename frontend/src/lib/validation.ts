import { z } from "zod";

/** Mirrors the backend password policy (app/core/security.py). */
export const passwordSchema = z
  .string()
  .min(10, "Password must be at least 10 characters")
  .refine(
    (p) => [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(p)).length >= 3,
    "Use at least three of: lowercase, uppercase, digit, symbol",
  );
