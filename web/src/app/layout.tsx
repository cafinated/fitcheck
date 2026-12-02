import "./globals.css";
import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = { title: "Fitcheck", description: "Personal outfit inspiration search" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="sticky top-0 z-20 border-b border-stone-200 bg-stone-50/90 backdrop-blur">
          <nav className="mx-auto flex max-w-7xl items-center gap-6 px-4 py-3">
            <Link href="/" className="text-lg font-semibold tracking-tight">fitcheck</Link>
            <Link href="/" className="text-sm text-stone-600 hover:text-stone-900">Search</Link>
            <Link href="/influencers" className="text-sm text-stone-600 hover:text-stone-900">Influencers</Link>
          </nav>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>
      </body>
    </html>
  );
}
