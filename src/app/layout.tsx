import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "Daily Assistant · A little clarity for your day",
  description: "Your day, your ideas, and your team. Together in one place.",
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
