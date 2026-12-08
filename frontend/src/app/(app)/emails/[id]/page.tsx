import { Suspense } from "react";

import { PageSkeleton } from "@/components/page-skeleton";

import { CampaignDetailView } from "./campaign-view";

export default function CampaignDetailPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <CampaignDetailView />
    </Suspense>
  );
}
