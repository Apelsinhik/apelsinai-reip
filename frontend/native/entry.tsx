import {
  ApplicationFooter,
  Button,
  Badge,
  EmptyState,
  LoadingState,
  BrandMark,
  BrandSignature,
  Breadcrumbs,
  ProductIdentity,
  applyProductMetadata,
  corporateName,
  createProductConfig,
  productAttributes,
} from "../private/native-brand/kit/dist/index.js";
import mark from "../private/native-brand/kit/dist/assets/apelsinai-mark.svg?url";
import light from "../private/native-brand/kit/dist/assets/apelsinai-mark-light.svg?url";
import ink from "../private/native-brand/kit/dist/assets/apelsinai-mark-mono-ink.svg?url";
import paper from "../private/native-brand/kit/dist/assets/apelsinai-mark-mono-paper.svg?url";
import favicon from "../private/native-brand/kit/dist/assets/apelsinai-favicon-32.png?url";
import fontNotice from "../private/native-brand/kit/dist/assets/OFL-Manrope.txt?url";
import type { EditionProfile, IdentityProps } from "../src/edition";
import { product } from "../src/product";
import "../private/native-brand/kit/dist/tokens.css";
import "../private/native-brand/kit/dist/styles.css";
import "../private/native-brand/kit/dist/brand-assets.css";
import "./theme.css";

const assets = { original: mark, light, ink, paper, favicon };

function Identity({ theme, full }: IdentityProps) {
  return (
    <ProductIdentity
      name={product.name}
      descriptor={product.descriptor}
      branding={<BrandSignature assets={assets} surface={theme} full={full} />}
    />
  );
}

export const edition: EditionProfile = {
  native: true,
  Action: ({ className, ...props }) => (
    <Button
      variant={className?.includes("button--primary") ? "primary" : "secondary"}
      className={className}
      busy={props["aria-busy"] === true || props["aria-busy"] === "true"}
      {...props}
    />
  ),
  Loading: LoadingState,
  StatusBadge: Badge,
  Empty: EmptyState,
  Identity,
  Mark: ({ theme }) => <BrandMark assets={assets} surface={theme} />,
  Breadcrumbs,
  Footer: ApplicationFooter,
  fontNotice,
  async presentDocument(source, choice) {
    const { presentDocument } = await import("./document-presentation");
    return presentDocument(source, choice, assets);
  },
  updateDocument({ title, theme, sidebar, navigation }) {
    const config = createProductConfig({
      ...product,
      brandSystemVersion: "1.0.0-rc.1",
      branding: "native",
      theme,
      sidebar,
      navigation,
    });
    const root = document.documentElement;
    root.dataset.reipEdition = "native";
    for (const [key, value] of Object.entries(productAttributes(config))) {
      if (value !== undefined) root.setAttribute(key, value);
    }
    applyProductMetadata(document, config, { name: corporateName, favicon });
    document.title = `${title} · ${corporateName} ${product.name}`;
  },
};
