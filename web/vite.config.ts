// Builds the voice page for the Python server (src/assistant/web/app.py): fixed names, no hash, to keep the
// URLs (/voice, /voice/app.js, /voice/app.css) and a "'self'" CSP with no inline script or style.
import { defineConfig } from "vite";

export default defineConfig({
  base: "/voice/",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsDir: "",
    // no modulepreload polyfill (a single JS file); nothing inline in the HTML
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    // CSS served as written (2 KB): no rewriting by the minifier, the served file is the source
    cssMinify: false,
    rolldownOptions: {
      input: "voice.html",
      output: {
        entryFileNames: "app.js",
        chunkFileNames: "app-[name].js",
        assetFileNames: (info) => (info.names.some((n) => n.endsWith(".css")) ? "app.css" : "[name][extname]"),
      },
    },
  },
});
