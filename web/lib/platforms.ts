import { siDrupal, siGatsby, siNextdotjs, siNuxt, siReact, siShopify, siShopware, siSquarespace, siWebflow, siWix } from "simple-icons";

export type Platform = { name: string; color: string; group: "Hosted" | "Open source" | "Enterprise" | "Headless and custom"; icon?: { path: string } };

/** Platforms ConvertIQ names. Anything else is shown as a custom store, never as unknown. Icons come from simple-icons (CC0); the rest get a brand-coloured mark. */
export const PLATFORMS: Platform[] = [
  { name: "Shopify", color: "#7ab55c", group: "Hosted", icon: siShopify },
  { name: "BigCommerce", color: "#5b6cf0", group: "Hosted" },
  { name: "Wix", color: "#0c6efc", group: "Hosted", icon: siWix },
  { name: "Squarespace", color: "#9aa3b2", group: "Hosted", icon: siSquarespace },
  { name: "Webflow", color: "#4353ff", group: "Hosted", icon: siWebflow },
  { name: "Shoplazza", color: "#ff6a3d", group: "Hosted" },
  { name: "Shopline", color: "#3b82f6", group: "Hosted" },
  { name: "Ecwid", color: "#2aa5e0", group: "Hosted" },
  { name: "GoDaddy", color: "#1bdbdb", group: "Hosted" },
  { name: "Weebly", color: "#2d8cff", group: "Hosted" },
  { name: "Zoho Commerce", color: "#e42527", group: "Hosted" },
  { name: "Dukaan", color: "#f5a524", group: "Hosted" },
  { name: "WooCommerce", color: "#a46497", group: "Open source" },
  { name: "Magento", color: "#f26322", group: "Open source" },
  { name: "PrestaShop", color: "#df0067", group: "Open source" },
  { name: "OpenCart", color: "#2bb3e6", group: "Open source" },
  { name: "Shopware", color: "#189eff", group: "Open source", icon: siShopware },
  { name: "nopCommerce", color: "#e8a33d", group: "Open source" },
  { name: "Drupal Commerce", color: "#3a8dde", group: "Open source", icon: siDrupal },
  { name: "WordPress", color: "#3b8fc4", group: "Open source" },
  { name: "Salesforce Commerce", color: "#00a1e0", group: "Enterprise" },
  { name: "SAP Commerce", color: "#2b9fe6", group: "Enterprise" },
  { name: "VTEX", color: "#f71963", group: "Enterprise" },
  { name: "commercetools", color: "#7cc4f0", group: "Enterprise" },
  { name: "Adobe Commerce", color: "#fa0f00", group: "Enterprise" },
  { name: "Next.js", color: "#e5e7eb", group: "Headless and custom", icon: siNextdotjs },
  { name: "Nuxt", color: "#00dc82", group: "Headless and custom", icon: siNuxt },
  { name: "React", color: "#61dafb", group: "Headless and custom", icon: siReact },
  { name: "Gatsby", color: "#a77bd8", group: "Headless and custom", icon: siGatsby },
  { name: "Any custom store", color: "#34d3b4", group: "Headless and custom" },
];
