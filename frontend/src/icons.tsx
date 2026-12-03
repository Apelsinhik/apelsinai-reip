import type { ReactNode } from "react";

export type IconName =
  | "menu"
  | "close"
  | "sun"
  | "moon"
  | "overview"
  | "source"
  | "dataset"
  | "registry"
  | "quality"
  | "analytics"
  | "settings"
  | "refresh"
  | "api"
  | "storage"
  | "info"
  | "chevron";

const paths: Record<IconName, ReactNode> = {
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  close: <path d="m6 6 12 12M6 18 18 6" />,
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5" />
    </>
  ),
  moon: <path d="M19.9 15A8 8 0 0 1 9 4.1 8.5 8.5 0 1 0 19.9 15Z" />,
  overview: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </>
  ),
  source: (
    <path d="M12 16V4m-4 4 4-4 4 4M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />
  ),
  dataset: (
    <>
      <ellipse cx="12" cy="5" rx="8" ry="3" />
      <path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7" />
    </>
  ),
  registry: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 9h18M8 9v11M13 13h5m-5 3h5" />
    </>
  ),
  quality: (
    <path d="M12 22s7-3.5 7-10V5l-7-3-7 3v7c0 6.5 7 10 7 10zm-3-10 2 2 4-4" />
  ),
  analytics: <path d="M4 4v16h16M8 16v-4m4 4V8m4 8v-6m4 6V6" />,
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M10.5 3h3l.5 2.4 1.7.7 2.1-1.3 2.1 2.1-1.3 2.1.7 1.7 2.4.5v3l-2.4.5-.7 1.7 1.3 2.1-2.1 2.1-2.1-1.3-1.7.7-.5 2.4h-3l-.5-2.4-1.7-.7-2.1 1.3-2.1-2.1 1.3-2.1-.7-1.7-2.4-.5v-3l2.4-.5.7-1.7-1.3-2.1 2.1-2.1 2.1 1.3 1.7-.7z" />
    </>
  ),
  refresh: (
    <path d="M20 11a8 8 0 0 0-13.7-5.7L4 8m0 0V3m0 5h5m-5 5a8 8 0 0 0 13.7 5.7L20 16m0 0v5m0-5h-5" />
  ),
  api: (
    <>
      <rect x="3" y="4" width="18" height="7" rx="2" />
      <rect x="3" y="13" width="18" height="7" rx="2" />
      <path d="M7 7.5h.01M7 16.5h.01m4-9h6m-6 9h6" />
    </>
  ),
  storage: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 14h18m-14 2.5h.01m3 0h.01M6 9.5h12" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5m0-8h.01" />
    </>
  ),
  chevron: <path d="m9 18 6-6-6-6" />,
};

export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[name]}
    </svg>
  );
}
