import { useEffect, useRef, useState } from "react";

async function authorizedHtml(route: string, signal?: AbortSignal) {
  const response = await fetch(route, { cache: "no-store", signal });
  if (!response.ok) {
    const reason =
      response.status === 403
        ? "Экспорт ограничен допуском источника."
        : "Сохранённый документ недоступен.";
    throw new Error(reason);
  }
  return response.text();
}

export function NativeDocumentView({
  route,
  present,
}: {
  route: string;
  present: (html: string) => Promise<string>;
}) {
  const [html, setHtml] = useState<string>();
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const frame = useRef<HTMLIFrameElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    void authorizedHtml(route, controller.signal)
      .then(present)
      .then((content) => {
        if (!controller.signal.aborted) setHtml(content);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(
            reason instanceof Error ? reason.message : "Ошибка оформления.",
          );
        }
      });
    return () => controller.abort();
  }, [route, present]);

  async function exportDocument(action: "print" | "html") {
    if (!html || busy) return;
    setBusy(true);
    try {
      await authorizedHtml(route);
      if (action === "print") {
        frame.current?.contentWindow?.print();
      } else {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(
          new Blob([html], { type: "text/html;charset=utf-8" }),
        );
        link.download = "reip-analytical-document-native.html";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 0);
      }
    } catch (reason) {
      setReady(false);
      setHtml(undefined);
      setError(reason instanceof Error ? reason.message : "Ошибка экспорта.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p>В диалоге печати выберите «Сохранить как PDF».</p>
      {error && (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      )}
      {!html && !error && (
        <p className="notice" role="status">
          Готовим локальное оформление…
        </p>
      )}
      <div className="form-actions">
        <button
          className="button button--primary"
          disabled={!ready || busy}
          onClick={() => void exportDocument("print")}
        >
          Печатать фирменную версию
        </button>
        <button
          className="button button--secondary"
          disabled={!ready || busy}
          onClick={() => void exportDocument("html")}
        >
          Скачать фирменный HTML
        </button>
      </div>
      {html && (
        <iframe
          ref={frame}
          title="Аналитический документ · локальное оформление"
          srcDoc={html}
          sandbox="allow-same-origin allow-modals"
          onLoad={() => {
            const content = frame.current?.contentDocument;
            if (content) void content.fonts.ready.then(() => setReady(true));
          }}
          style={{ width: "100%", height: "70vh", border: 0, marginTop: 12 }}
        />
      )}
    </>
  );
}
