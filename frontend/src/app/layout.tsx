import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "IntrinsicEdge",
  description: "DCF, reverse-DCF and Monte Carlo valuation sandbox for beginners",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
