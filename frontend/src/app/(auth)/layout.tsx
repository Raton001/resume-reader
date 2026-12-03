import { FileScan, ShieldCheck } from "lucide-react";

export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="grid min-h-svh lg:grid-cols-2">
      <div className="flex flex-col gap-4 p-6 md:p-10">
        <div className="flex items-center gap-2 font-semibold">
          <span className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <FileScan className="size-4" />
          </span>
          ResumeExtractor
        </div>
        <div className="flex flex-1 items-center justify-center">
          <div className="w-full max-w-sm">{children}</div>
        </div>
      </div>
      <div className="relative hidden overflow-hidden bg-gradient-to-br from-indigo-600 via-indigo-700 to-violet-800 lg:flex lg:flex-col lg:justify-end lg:p-12">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_30%_20%,rgba(255,255,255,0.18),transparent_45%)]" />
        <div className="relative max-w-md text-white">
          <h2 className="text-3xl font-semibold tracking-tight">Turn thousands of resumes into a clean candidate list.</h2>
          <p className="mt-3 text-indigo-100">
            Upload PDFs, Word files and ZIP/RAR archives in bulk. Names, emails and phone numbers are extracted
            automatically, reviewed by your team, and exported to Excel.
          </p>
          <p className="mt-8 flex items-center gap-2 text-sm text-indigo-200">
            <ShieldCheck className="size-4" /> Resumes are private to your organization and never publicly accessible.
          </p>
        </div>
      </div>
    </div>
  );
}
