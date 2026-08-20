import type { Metadata } from "next";
import { Inter } from "next/font/google";
import { ThemeProvider } from "next-themes";
import { QueryProvider } from "@/components/providers/QueryProvider";
import { AuthProvider } from "@/contexts/AuthContext";
import { ToastProvider } from "@/hooks/use-toast";
import "@/styles/globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title:       { default: "TopperGrade", template: "%s — TopperGrade" },
  description: "AI-Powered Answer Sheet Grading Platform for teachers and schools.",
  keywords:    ["answer sheet grading", "AI grading", "OCR", "exam grading", "TopperGrade"],
  authors:     [{ name: "Sarjan Pratap", url: "mailto:sarjanpratap@gmail.com" }],
  icons:       { icon: "/logo.png", apple: "/logo.png" },
  openGraph: {
    title:       "TopperGrade",
    description: "Grade 200 answer sheets in under 5 minutes with AI.",
    images:      [{ url: "/logo.png" }],
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={inter.variable}>
      <body className="font-sans antialiased">
        <ThemeProvider
          attribute="class"
          defaultTheme="system"
          enableSystem
          disableTransitionOnChange
        >
          <QueryProvider>
            <ToastProvider>
              <AuthProvider>
                {children}
              </AuthProvider>
            </ToastProvider>
          </QueryProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
