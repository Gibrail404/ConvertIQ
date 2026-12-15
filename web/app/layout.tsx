import type { Metadata } from "next";
import { Providers } from "@/components/providers";
import "./globals.css";
import "./theme.css";

export const metadata: Metadata = { title: "ConvertIQ", description: "Scan any online store, see what to fix first, and prove each change works." };
const THEME_INIT = `try{var t=localStorage.getItem("convertiq-theme");document.documentElement.dataset.theme=t==="light"?"light":"dark"}catch(e){document.documentElement.dataset.theme="dark"}`;
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en" data-theme="dark" suppressHydrationWarning><head><script dangerouslySetInnerHTML={{ __html: THEME_INIT }} /></head><body><Providers>{children}</Providers></body></html>;
}
