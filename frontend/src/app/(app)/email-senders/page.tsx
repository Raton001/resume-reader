import type { Metadata } from "next";

import { SendersView } from "./senders-view";

export const metadata: Metadata = { title: "Email Senders" };

export default function EmailSendersPage() {
  return <SendersView />;
}
