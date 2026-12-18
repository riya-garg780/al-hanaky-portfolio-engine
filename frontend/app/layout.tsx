import "./globals.css";
import type { ReactNode } from "react";
import { AuthProvider } from "@/lib/auth";
import { Shell } from "@/components/shell";

export const metadata = { title: "Al Hanaky Portfolio Engine", description: "Preferred Square portfolio reporting platform" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body><AuthProvider><Shell>{children}</Shell></AuthProvider></body>
    </html>
  );
}
