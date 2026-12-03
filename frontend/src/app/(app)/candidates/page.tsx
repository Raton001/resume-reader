import type { Metadata } from "next";
import { Suspense } from "react";

import { PageSkeleton } from "@/components/page-skeleton";

import { CandidatesView } from "./candidates-view";

export const metadata: Metadata = { title: "Candidates" };

export default function CandidatesPage() {
  return (
    <Suspense fallback={<PageSkeleton rows={10} />}>
      <CandidatesView />
    </Suspense>
  );
}
