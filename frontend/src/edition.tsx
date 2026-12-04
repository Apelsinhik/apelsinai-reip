import type { Presentation, PrintSource } from "./print-source";
import type {
  ActionProps,
  EmptyNoticeProps,
  NoticeLoadingProps,
  StatusBadgeProps,
} from "./component-ui";
import type { ComponentType, ReactNode } from "react";
import {
  product,
  type NavigationEntry,
  type Sidebar,
  type Theme,
} from "./product";

export interface IdentityProps {
  theme: Theme;
  full?: boolean;
}

export type Crumb = { label: string; href?: string };

export interface EditionProfile {
  native: boolean;
  Action?: ComponentType<ActionProps>;
  Loading?: ComponentType<NoticeLoadingProps>;
  StatusBadge?: ComponentType<StatusBadgeProps>;
  Empty?: ComponentType<EmptyNoticeProps>;
  Identity: ComponentType<IdentityProps>;
  Mark: ComponentType<Pick<IdentityProps, "theme">>;
  Breadcrumbs: ComponentType<{ entries: readonly Crumb[] }>;
  Footer: ComponentType<{ children: ReactNode }>;
  fontNotice?: string;
  updateDocument: (options: {
    title: string;
    theme: Theme;
    sidebar: Sidebar;
    navigation: NavigationEntry[];
  }) => void;
  presentDocument?: (
    source: PrintSource,
    choice: Presentation,
  ) => Promise<string>;
}

function Identity() {
  return (
    <span className="product-name">
      <strong>{product.name}</strong>
      <span>{product.descriptor}</span>
    </span>
  );
}

function Breadcrumbs({ entries }: { entries: readonly Crumb[] }) {
  return (
    <nav className="breadcrumbs" aria-label="Путь к странице">
      <ol>
        {entries.map(({ label, href }, index) => (
          <li key={label}>
            {index > 0 && <span aria-hidden="true">/</span>}
            {index === entries.length - 1 ? (
              <span aria-current="page">{label}</span>
            ) : href ? (
              <a href={href}>{label}</a>
            ) : (
              <span>{label}</span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}

export const edition: EditionProfile = {
  native: false,
  Identity,
  Mark: () => <span>{product.name}</span>,
  Breadcrumbs,
  Footer: ({ children }) => <footer>{children}</footer>,
  updateDocument({ title, theme }) {
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.dataset.reipEdition = "public";
    document.title = `${title} · ${product.name}`;
  },
};
