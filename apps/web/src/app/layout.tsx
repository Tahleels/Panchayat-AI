import type { Metadata, Viewport } from "next";
import { Azeret_Mono, Inter_Tight, Work_Sans } from "next/font/google";

import { SmoothScroll } from "@/components/site/smooth-scroll";
import { TooltipProvider } from "@/components/ui/tooltip";

import "./globals.css";

const workSans = Work_Sans({ variable: "--font-work-sans", subsets: ["latin"] });
const azeretMono = Azeret_Mono({ variable: "--font-azeret-mono", subsets: ["latin"] });
const display = Inter_Tight({ variable: "--font-display", subsets: ["latin"], weight: ["500", "600", "700"] });

export const metadata: Metadata = {
  title: "Panchayat AI — The Living Council",
  description:
    "Ask a 'what if'. A council of AI specialists researches, debates and fact-checks it live, then hands you a trade-off report.",
};

export const viewport: Viewport = {
  themeColor: "#1d1d1d",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${workSans.variable} ${azeretMono.variable} ${display.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <SmoothScroll>
          <TooltipProvider delayDuration={150}>{children}</TooltipProvider>
        </SmoothScroll>
      </body>
    </html>
  );
}
