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
import printCss from "./print.css?raw";
import { PrintLayout } from "./print-layout";
import type { Presentation, PrintSource } from "../src/print-source";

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

export async function presentDocument(
  source: PrintSource,
  choice: Presentation,
  assets: BrandAssets,
) {
  const [mark, latin, cyrillic] = await Promise.all([
    embedded(assets.ink),
    embedded(fontLatin),
    embedded(fontCyrillic),
  ]);
  const scratch = document.createElement("template");
  scratch.innerHTML = renderToStaticMarkup(
    <BrandSignature assets={assets} surface="light" full monochrome />,
  );
  const signature = scratch.content.querySelector(".ap-ui-signature");
  const image = signature?.querySelector("img");
  if (!signature || !image) throw new Error("Фирменная подпись недоступна.");
  image.src = mark;
  signature.setAttribute("role", "img");
  signature.setAttribute("aria-label", "APELSINAI");
  const fonts = brandCss
    .replace("./assets/manrope-latin-wght-normal.woff2", latin)
    .replace("./assets/manrope-cyrillic-wght-normal.woff2", cyrillic);
  const markup = renderToStaticMarkup(
    <PrintLayout
      source={source}
      choice={choice}
      signature={
        <div
          className="print-signature"
          dangerouslySetInnerHTML={{ __html: signature.outerHTML }}
        />
      }
      stylesheet={tokens + fonts + printCss}
    />,
  );
  return (
    "<!doctype html>\n" +
    markup.replace(
      "</body>",
      "<!--" + notice.replaceAll("--", "—") + "--></body>",
    )
  );
}
