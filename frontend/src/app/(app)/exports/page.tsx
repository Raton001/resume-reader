import type { Metadata } from "next";

import { ExportsView } from "./exports-view";

export const metadata: Metadata = { title: "Export History" };

export default function ExportsPage() {
  return <ExportsView />;
}
