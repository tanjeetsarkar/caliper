import type { DashboardTheme } from "../api/dashboards";

export interface ThemeSpec {
  label: string;
  description: string;
  background: string;
  palette: string[];
}

/** Every palette colour has at least 3:1 contrast against its background (WCAG 1.4.11). */
export const THEMES: Record<DashboardTheme, ThemeSpec> = {
  default: {
    label: "Default",
    description: "Calm blues and earth tones.",
    background: "#ffffff",
    palette: ["#2f5f8a", "#b35c00", "#2e7d4f", "#7b4fa0", "#b3373f", "#00707a"],
  },
  colorblind: {
    label: "Colour-blind safe",
    description: "Okabe–Ito based colours that stay distinct for common colour-vision deficiencies.",
    background: "#ffffff",
    palette: ["#0072b2", "#c85400", "#007a5a", "#a6447a", "#8a6300", "#3d3d3d"],
  },
  high_contrast: {
    label: "High contrast",
    description: "Strong colours and borders for low-vision readers and projectors.",
    background: "#ffffff",
    palette: ["#000000", "#0047ab", "#b00020", "#006400", "#5b2c83", "#8b4000"],
  },
  dark: {
    label: "Dark",
    description: "Light colours on a dark background.",
    background: "#151b23",
    palette: ["#7cc4fa", "#fbbf77", "#86efac", "#f0abfc", "#fca5a5", "#5eead4"],
  },
};

export function relativeLuminance(hex: string): number {
  const channels = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16) / 255);
  const [r, g, b] = channels.map((value) => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(a: string, b: string): number {
  const [light, dark] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}
