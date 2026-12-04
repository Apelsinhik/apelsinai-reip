import type { ButtonHTMLAttributes, ReactNode } from "react";
import { edition } from "@reip/edition";

export type StatusTone = "neutral" | "success" | "warning" | "error" | "info";

export type ActionProps = ButtonHTMLAttributes<HTMLButtonElement>;
export type NoticeLoadingProps = { label: string };
export type StatusBadgeProps = { tone?: StatusTone; children: ReactNode };
export type EmptyNoticeProps = { title: string; description?: string };

export function ActionButton({ type = "submit", ...props }: ActionProps) {
  const Native = edition.Action;
  return Native ? (
    <Native type={type} {...props} />
  ) : (
    <button type={type} {...props} />
  );
}

export function BusyNotice({ label }: NoticeLoadingProps) {
  const Native = edition.Loading;
  return Native ? (
    <div className="notice notice--loading">
      <Native label={label} />
    </div>
  ) : (
    <p className="notice notice--loading" role="status" aria-busy="true">
      {label}…
    </p>
  );
}

export function StatusBadge({ tone = "neutral", children }: StatusBadgeProps) {
  const Native = edition.StatusBadge;
  return Native ? (
    <Native tone={tone}>{children}</Native>
  ) : (
    <span className={`tag tag--${tone}`}>{children}</span>
  );
}

export function EmptyNotice({ title, description }: EmptyNoticeProps) {
  const Native = edition.Empty;
  return Native ? (
    <Native title={title} description={description} />
  ) : (
    <div className="notice">
      <strong>{title}</strong>
      {description && <p>{description}</p>}
    </div>
  );
}
