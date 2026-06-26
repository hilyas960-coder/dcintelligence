// @ts-check
import { defineConfig } from "astro/config";
import sitemap from "@astrojs/sitemap";

// SITE_URL is set per environment (Vercel/Netlify inject it; falls back for local).
export default defineConfig({
  site: process.env.SITE_URL || "https://dcintel.example.com",
  trailingSlash: "always",
  integrations: [sitemap()],
});
