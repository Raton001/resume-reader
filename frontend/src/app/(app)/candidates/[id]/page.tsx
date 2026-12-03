import { Suspense } from "react";

import { PageSkeleton } from "@/components/page-skeleton";

import { CandidateDetailView } from "./detail-view";

export default function CandidateDetailPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <CandidateDetailView />
    </Suspense>
  );
}
