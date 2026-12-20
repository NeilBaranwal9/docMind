import type { Metadata } from "next";
import { Inter, JetBrains_Mono, Newsreader } from "next/font/google";
import { CommandBar } from "@/components/CommandBar";
import { DocMindProvider } from "@/components/DocMindProvider";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const newsreader = Newsreader({
  subsets: ["latin"],
  variable: "--font-newsreader",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-jetbrains-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "DocMind | Multi-Tenant Compliance & Temporal RAG Workbench",
  description:
    "PostgreSQL RLS-enforced policy intelligence, bounding-box PDF verification, retrieval telemetry, and temporal amendment diff workbench.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${newsreader.variable} ${jetbrainsMono.variable} dark`}
    >
      <body className="min-h-screen bg-canvas text-ink-primary font-sans antialiased">
        <DocMindProvider>
          <CommandBar />
          <main className="w-full">{children}</main>
        </DocMindProvider>
      </body>
    </html>
  );
}
