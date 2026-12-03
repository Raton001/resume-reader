import { Suspense } from "react";

import { PageSkeleton } from "@/components/page-skeleton";

import { BatchDetailView } from "./batch-view";

export default function BatchDetailPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <BatchDetailView />
    </Suspense>
  );
}
