import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { edition } from "@reip/edition";
import { Icon, type IconName } from "./icons";
import {
  product,
  type NavigationEntry,
  type Sidebar,
  type Theme,
} from "./product";
import "./shell.css";

type Item = NavigationEntry & { path: string; icon: IconName };
export type NavigationGroup = { title: string; items: Item[] };

function usePreference<T extends string>(key: string, initial: T, other: T) {
  const name = "reip-ui-" + key;
  const [value, setValue] = useState<T>(() => {
    try {
      return localStorage.getItem(name) === other ? other : initial;
    } catch {
      return initial;
    }
  });
  function toggle() {
    const next = value === initial ? other : initial;
    setValue(next);
    try {
      localStorage.setItem(name, next);
    } catch {
      // Preferences still work for this page when browser storage is disabled.
    }
  }
  return [value, toggle] as const;
}

function Navigation({
  groups,
  current,
  compact,
  onNavigate,
}: {
  groups: NavigationGroup[];
  current?: string;
  compact?: boolean;
  onNavigate?: () => void;
}) {
  return (
    <nav className="navigation" aria-label="Основная навигация">
      {groups.map(({ title, items }) => (
        <div className="nav-group" key={title}>
          <p className="nav-group-title">{title}</p>
          {items.map(({ id, href, label, icon }) => (
            <a
              key={id}
              className="nav-link"
              href={href}
              aria-current={id === current ? "page" : undefined}
              aria-label={compact ? label : undefined}
              title={compact ? label : undefined}
              onClick={onNavigate}
            >
              <Icon name={icon} />
              <span>{label}</span>
            </a>
          ))}
        </div>
      ))}
    </nav>
  );
}

export function ApplicationShell({
  children,
  groups,
  current,
  home,
  title,
  intro,
}: {
  children: ReactNode;
  groups: NavigationGroup[];
  current?: string;
  home: string;
  title: string;
  intro?: string;
}) {
  const [theme, toggleTheme] = usePreference<Theme>("theme", "light", "dark");
  const [sidebar, toggleSidebar] = usePreference<Sidebar>(
    "sidebar",
    "expanded",
    "compact",
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const { Identity, Mark, Breadcrumbs, Footer } = edition;
  const compact = sidebar === "compact";
  const section = groups.find(({ items }) =>
    items.some(({ id }) => id === current),
  )?.title;

  useLayoutEffect(() => {
    edition.updateDocument({
      title,
      theme,
      sidebar,
      navigation: groups.flatMap(({ items }) =>
        items.map(({ id, label, path }) => ({ id, label, href: path })),
      ),
    });
  }, [groups, sidebar, theme, title]);

  useEffect(() => {
    const desktop = matchMedia("(min-width: 960px)");
    const closeOnResize = (event: MediaQueryListEvent) => {
      if (event.matches) dialog.current?.close();
    };
    desktop.addEventListener("change", closeOnResize);
    return () => desktop.removeEventListener("change", closeOnResize);
  }, []);

  const crumbs: { label: string; href?: string }[] = [
    { label: "Обзор", href: home },
  ];
  if (section && section !== "Рабочая область") crumbs.push({ label: section });
  if (current !== "overview") crumbs.push({ label: title });

  return (
    <div className="shell" data-sidebar={sidebar}>
      <a className="skip-link" href="#main">
        Перейти к содержимому
      </a>
      <aside className="sidebar">
        <a className="brand" href={home} aria-label="REIP · Обзор">
          {compact ? <Mark theme="dark" /> : <Identity theme="dark" />}
        </a>
        <Navigation groups={groups} current={current} compact={compact} />
      </aside>
      <div className="workspace">
        <header className="topbar">
          <button
            type="button"
            className="shell-icon sidebar-toggle"
            aria-label={
              compact ? "Развернуть боковую панель" : "Свернуть боковую панель"
            }
            aria-expanded={!compact}
            onClick={toggleSidebar}
          >
            <Icon name="menu" />
          </button>
          <button
            type="button"
            className="shell-icon mobile-toggle"
            ref={mobileToggle}
            aria-label="Открыть навигацию"
            aria-controls="mobile-navigation"
            aria-expanded={mobileOpen}
            onClick={() => {
              dialog.current?.showModal();
              setMobileOpen(true);
            }}
          >
            <Icon name="menu" />
            <span>Меню</span>
          </button>
          <a className="mobile-brand" href={home} aria-label="REIP · Обзор">
            <Mark theme={theme} />
            {edition.native && <strong>{product.name}</strong>}
          </a>
          <Breadcrumbs entries={crumbs} />
          <span className="environment">Локальная среда</span>
          <button
            type="button"
            className="shell-icon theme-toggle"
            aria-label={
              theme === "dark"
                ? "Включить светлую тему"
                : "Включить тёмную тему"
            }
            aria-pressed={theme === "dark"}
            title={theme === "dark" ? "Светлая тема" : "Тёмная тема"}
            onClick={toggleTheme}
          >
            <Icon name={theme === "dark" ? "sun" : "moon"} />
          </button>
        </header>
        <main id="main" className="content" tabIndex={-1}>
          <div className="page-heading">
            <h1>{title}</h1>
            {intro && <p>{intro}</p>}
          </div>
          {children}
          {current === "overview" && edition.native && (
            <section className="product-about" aria-label="О продукте">
              <Identity theme={theme} full />
              <p>Версия {product.version}</p>
            </section>
          )}
        </main>
        <Footer>
          <div className="shell-footer">
            <span>
              {product.name} · {product.descriptor} · {product.version}
            </span>
            {edition.fontNotice && (
              <a href={edition.fontNotice}>Лицензия Manrope</a>
            )}
          </div>
        </Footer>
      </div>
      <dialog
        id="mobile-navigation"
        className="mobile-navigation"
        aria-labelledby="mobile-navigation-title"
        ref={dialog}
        onClose={() => {
          setMobileOpen(false);
          if (!matchMedia("(min-width: 960px)").matches)
            mobileToggle.current?.focus();
        }}
      >
        <div className="mobile-navigation-heading">
          <div id="mobile-navigation-title">
            <Identity theme="dark" />
          </div>
          <button
            type="button"
            className="shell-icon"
            aria-label="Закрыть навигацию"
            autoFocus
            onClick={() => dialog.current?.close()}
          >
            <Icon name="close" />
          </button>
        </div>
        <Navigation
          groups={groups}
          current={current}
          onNavigate={() => dialog.current?.close()}
        />
      </dialog>
    </div>
  );
}
