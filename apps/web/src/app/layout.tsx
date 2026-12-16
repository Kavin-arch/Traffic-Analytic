import type { Metadata } from "next";
import "./globals.css";
import "maplibre-gl/dist/maplibre-gl.css";
import Providers from "./providers";

export const metadata: Metadata = {
  title: "Traffic Operations | City Traffic Analytics",
  description: "Real-time traffic operations and congestion analytics.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><Providers>{children}</Providers></body></html>;
}
