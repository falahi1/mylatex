/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/",
  build: { outDir: "dist" },
  test: { environment: "jsdom", setupFiles: "src/test/setup.ts", sequence: { hooks: "list" }, css: { include: [/tokens.css/] } },
});
