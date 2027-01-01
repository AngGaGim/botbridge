import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
export default defineConfig({
  base: "/console/",
  plugins: [vue()],
  build: { outDir: "../src/botbridge/static", emptyOutDir: true },
  server: {
    host: "127.0.0.1",
    proxy: Object.fromEntries(
      ["/v1", "/docs", "/openapi.json", "/health"].map((key) => [
        key,
        "http://127.0.0.1:8000",
      ]),
    ),
  },
});
