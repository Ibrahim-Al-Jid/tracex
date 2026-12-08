/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Same-origin in production: the gateway sends /v1 and /auth to the API and serves the SPA for everything else.
  // 127.0.0.1 rather than localhost: a runner may resolve localhost to ::1 while the API listens on IPv4 only.
  server: { proxy: { "/v1": "http://127.0.0.1:8000", "/auth": "http://127.0.0.1:8000" } },
  // Split the dependencies away from our own code so a change to a page does not
  // invalidate the cached vendor chunk, and so the entry chunk stays small.
  build: {
    rolldownOptions: {
      output: { codeSplitting: { groups: [{ name: "vendor", test: /node_modules/ }] } },
    },
  },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/testing/setup.ts"], exclude: ["e2e/**", "node_modules/**", "dist/**"] },
});
