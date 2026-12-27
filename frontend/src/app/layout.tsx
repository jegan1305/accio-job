import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth-context";
import { AppHeader } from "@/components/AppHeader";
import { AuthModal } from "@/components/AuthModal";

export const metadata: Metadata = {
  title: "Twiggy Genie — FoodGuard Verified AI Ordering",
  description:
    "Safety-first food discovery and ordering powered by FoodGuard, SmartRank, TrustLens, Streamable HTTP MCP, and LangGraph.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <AuthProvider>
          <AppHeader />
          <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">{children}</main>
          <AuthModal />
        </AuthProvider>
      </body>
    </html>
  );
}
