import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "SignalForge — Live Market Intelligence",
  description: "Explainable real-time market intelligence built from public signals.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
