import type { Metadata } from "next";

import { HistoryView } from "./history-view";

export const metadata: Metadata = { title: "Upload History" };

export default function UploadHistoryPage() {
  return <HistoryView />;
}
