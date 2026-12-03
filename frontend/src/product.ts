import pkg from "../package.json";

export const product = {
  name: "REIP",
  descriptor: "Real Estate Intelligence Platform",
  version: pkg.version,
  profile: "enterprise",
  density: "standard",
  locale: "ru",
} as const;

export type Theme = "light" | "dark";
export type Sidebar = "expanded" | "compact";

export interface NavigationEntry {
  id: string;
  label: string;
  href: string;
}
