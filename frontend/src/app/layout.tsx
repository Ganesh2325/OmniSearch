import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "OmniSearch — Unified Search & Analytics",
  description: "Search across engines, compare consensus side-by-side, and analyze real-time latency, accuracy, and evals.",
  icons: {
    icon: "/logos/omnisearch.svg",
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="dark" suppressHydrationWarning>
      <body>{children}</body>
    </html>
  );
}
