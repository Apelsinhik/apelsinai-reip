import { useEffect, useMemo, useRef, useState } from "react";
import { ActionButton, BusyNotice } from "./component-ui";
import {
  profileTitles,
  type PassportProfile,
  type Presentation,
  type PrintSource,
} from "./print-source";

async function authorizedSource(route: string, signal?: AbortSignal) {
  const response = await fetch(route, { cache: "no-store", signal });
  if (!response.ok) {
    throw new Error(
      response.status === 403
        ? "Экспорт ограничен допуском источника."
        : "Сохранённый документ недоступен.",
    );
  }
  const value = (await response.json()) as PrintSource;
  if (!value.document || !/^[a-f0-9]{64}$/i.test(value.sha256)) {
    throw new Error("Ответ не содержит сохранённую версию и её SHA-256.");
  }
  return value;
}

function profileFromUrl(value: string | null): PassportProfile {
  return value === "full" || value === "custom" ? value : "executive";
}

function message(reason: unknown) {
  return reason instanceof Error
    ? reason.message
    : "Ошибка оформления документа.";
}

export function NativeDocumentView({
  route,
  present,
}: {
  route: string;
  present: (source: PrintSource, presentation: Presentation) => Promise<string>;
}) {
  const [source, setSource] = useState<PrintSource>();
  const [profile, setProfile] = useState(() =>
    profileFromUrl(new URLSearchParams(location.search).get("profile")),
  );
  const [sections, setSections] = useState(() => {
    const values = new URLSearchParams(location.search).get("sections");
    return values === null
      ? ["profile", "gis", "market_history"]
      : values.split(",");
  });
  const [output, setOutput] = useState<{
    options: Presentation;
    html: string;
  }>();
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const frame = useRef<HTMLIFrameElement>(null);
  const options = useMemo(() => ({ profile, sections }), [profile, sections]);
  const isPassport = source?.document.kind === "passport";
  const html = output?.options === options ? output.html : undefined;

  useEffect(() => {
    const controller = new AbortController();
    void authorizedSource(route, controller.signal).then(
      setSource,
      (reason: unknown) => {
        if (!controller.signal.aborted) setError(message(reason));
      },
    );
    return () => controller.abort();
  }, [route]);

  useEffect(() => {
    if (!source) return;
    let active = true;
    setReady(false);
    setError("");
    void present(source, options).then(
      (value) => {
        if (active) setOutput({ options, html: value });
      },
      (reason: unknown) => {
        if (active) setError(message(reason));
      },
    );
    return () => {
      active = false;
    };
  }, [source, options, present]);

  async function exportDocument(action: "print" | "html") {
    if (!html || !source || !ready || busy) return;
    setBusy(true);
    try {
      const current = await authorizedSource(route);
      if (
        current.id !== source.id ||
        current.version !== source.version ||
        current.sha256 !== source.sha256
      ) {
        throw new Error("Исходная версия изменилась. Откройте её заново.");
      }
      if (action === "print") {
        frame.current?.contentWindow?.print();
      } else {
        const link = document.createElement("a");
        const url = URL.createObjectURL(
          new Blob([html], { type: "text/html;charset=utf-8" }),
        );
        link.href = url;
        link.download =
          "reip-" +
          (isPassport ? profile : "report") +
          "-" +
          source.id +
          ".html";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 0);
      }
    } catch (reason) {
      setReady(false);
      setSource(undefined);
      setOutput(undefined);
      setError(message(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="data-stack">
      {isPassport && (
        <>
          <label className="field">
            Профиль паспорта
            <select
              value={profile}
              disabled={busy}
              onChange={(event) =>
                setProfile(profileFromUrl(event.currentTarget.value))
              }
            >
              {Object.entries(profileTitles).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          {profile === "custom" && (
            <fieldset disabled={busy}>
              <legend>Разделы пользовательского паспорта</legend>
              <p className="panel-description">
                Идентичность, исходная версия и SHA-256, аналитическая дата,
                источники, допуски и ограничения включаются всегда.
              </p>
              {source.document.sections
                .filter((part) => part.key !== "limitations")
                .map((part) => (
                  <label className="checkbox-field" key={part.key}>
                    <input
                      type="checkbox"
                      checked={sections.includes(part.key)}
                      onChange={(event) => {
                        const checked = event.currentTarget.checked;
                        setSections((current) =>
                          checked
                            ? [...current, part.key]
                            : current.filter((key) => key !== part.key),
                        );
                      }}
                    />
                    {part.title}
                  </label>
                ))}
            </fieldset>
          )}
          {profile === "executive" && (
            <p className="panel-description">
              Краткий профиль показывает основные сохранённые значения и
              результаты. Для всех доказательств и приложений выберите полный
              паспорт.
            </p>
          )}
        </>
      )}
      <p>В диалоге печати выберите «Сохранить как PDF».</p>
      {error && (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )}
      {!html && !error && <BusyNotice label="Готовим локальное оформление" />}
      <div className="form-actions">
        <ActionButton
          className="button button--primary"
          type="button"
          disabled={!html || !ready || busy}
          onClick={() => void exportDocument("print")}
        >
          Печатать фирменную версию
        </ActionButton>
        <ActionButton
          className="button button--secondary"
          type="button"
          disabled={!html || !ready || busy}
          onClick={() => void exportDocument("html")}
        >
          Скачать фирменный HTML
        </ActionButton>
      </div>
      {html && (
        <iframe
          ref={frame}
          title="Аналитический документ · локальное оформление"
          srcDoc={html}
          sandbox="allow-same-origin allow-modals"
          onLoad={() => {
            const content = frame.current?.contentDocument;
            if (content)
              void content.fonts.ready.then(() => {
                if (frame.current?.contentDocument === content) setReady(true);
              });
          }}
          style={{ width: "100%", height: "70vh", border: 0 }}
        />
      )}
    </div>
  );
}
