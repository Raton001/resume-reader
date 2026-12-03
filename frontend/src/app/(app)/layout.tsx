import { Suspense } from "react";

import { AppSidebar } from "@/components/app-sidebar";
import { AuthGate } from "@/components/auth-provider";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <AuthGate>
      <SidebarProvider>
        <Suspense>
          <AppSidebar />
        </Suspense>
        <SidebarInset className="min-w-0">{children}</SidebarInset>
      </SidebarProvider>
    </AuthGate>
  );
}
