import { renderToStaticMarkup } from "react-dom/server";
import {
  BrandSignature,
  type BrandAssets,
} from "../private/native-brand/kit/dist/index.js";
import fontLatin from "../private/native-brand/kit/dist/assets/manrope-latin-wght-normal.woff2?url";
import fontCyrillic from "../private/native-brand/kit/dist/assets/manrope-cyrillic-wght-normal.woff2?url";
import notice from "../private/native-brand/kit/dist/assets/OFL-Manrope.txt?raw";
import brandCss from "../private/native-brand/kit/dist/brand-assets.css?raw";
import tokens from "../private/native-brand/kit/dist/tokens.css?raw";

async function embedded(url: string): Promise<string> {
  const asset = new URL(url, window.location.origin);
  if (asset.origin !== window.location.origin) {
    throw new Error("Рабочая тема может загружать только локальные ресурсы.");
  }
  const response = await fetch(asset, { cache: "force-cache" });
  if (!response.ok) throw new Error("Не удалось загрузить ресурс оформления.");
  const blob = await response.blob();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(String(reader.result)));
    reader.addEventListener("error", () => reject(reader.error));
    reader.readAsDataURL(blob);
  });
}

export async function presentDocument(html: string, assets: BrandAssets) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const header = doc.querySelector("body > header");
  const canonicalName = header?.querySelector(":scope > strong");
  if (!header || !canonicalName || !header.querySelector("h1")) {
    throw new Error("Формат сохранённого аналитического документа неизвестен.");
  }

  const [mark, latin, cyrillic] = await Promise.all([
    embedded(assets.ink),
    embedded(fontLatin),
    embedded(fontCyrillic),
  ]);
  const scratch = doc.createElement("template");
  scratch.innerHTML = renderToStaticMarkup(
    <BrandSignature assets={assets} surface="light" full monochrome />,
  );
  const signature = scratch.content.querySelector(".ap-ui-signature");
  const img = signature?.querySelector("img");
  if (!signature || !img) throw new Error("Фирменная подпись недоступна.");
  img.src = mark;
  signature.setAttribute("role", "img");
  signature.setAttribute("aria-label", "APELSINAI");
  canonicalName.replaceWith(signature);

  doc.documentElement.setAttribute("data-apelsinai", "");
  doc.documentElement.dataset.theme = "light";
  doc.documentElement.dataset.profile = "enterprise";
  doc.documentElement.dataset.presentation = "reip-native-1";
  const csp = doc.createElement("meta");
  csp.httpEquiv = "Content-Security-Policy";
  csp.content =
    "default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; form-action 'none'";
  doc.head.prepend(csp);
  const style = doc.createElement("style");
  const fonts = brandCss
    .replace("./assets/manrope-latin-wght-normal.woff2", latin)
    .replace("./assets/manrope-cyrillic-wght-normal.woff2", cyrillic);
  style.textContent =
    tokens +
    fonts +
    `
    html {
      font-family: var(--ap-semantic-font-family), Arial, sans-serif;
      color: var(--ap-semantic-text-primary);
      background: var(--ap-semantic-surface-panel);
    }
    header { border-top-color: var(--ap-semantic-border-control); }
    header > .ap-ui-signature[data-full] {
      --ui-mark: 16mm;
      padding: 2.67mm;
      gap: calc(var(--ui-mark) * var(--ap-component-developer-master-gap-ratio));
      color: var(--ap-brand-ink);
    }
    header > .ap-ui-signature[data-full] .ap-ui-wordmark {
      font-size: calc(var(--ui-mark) * var(--ap-component-developer-wordmark-ratio));
    }
    header > .ap-ui-signature[data-full] .ap-ui-tagline { display: block; }
    h2 { color: var(--ap-semantic-text-primary); }
    .presentation-note { font-size: 9pt; color: var(--ap-semantic-text-muted); }`;
  doc.head.append(style);
  const template = doc.createElement("p");
  template.className = "presentation-note";
  template.textContent = "Локальное оформление APELSINAI · шаблон 1";
  header.append(template);
  doc.body.append(doc.createComment(notice.replaceAll("--", "—")));

  return "<!doctype html>\n" + doc.documentElement.outerHTML;
}
