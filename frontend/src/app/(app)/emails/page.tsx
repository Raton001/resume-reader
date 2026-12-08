import type { Metadata } from "next";

import { CampaignsView } from "./campaigns-view";

export const metadata: Metadata = { title: "Email Campaigns" };

export default function EmailCampaignsPage() {
  return <CampaignsView />;
}
