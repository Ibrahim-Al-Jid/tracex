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
  test: {
    environment: "jsdom", globals: true, setupFiles: ["./src/testing/setup.ts"],
    exclude: ["e2e/**", "e2e-docker/**", "node_modules/**", "dist/**"],
    // Measured, not chosen: these are the numbers the `web` job printed on its first run with the V8 provider, rounded
    // down to the whole percent - 87.87 statements, 81.28 branches, 87.75 functions and 90.25 lines over `src`. A change
    // that lowers any of them fails here, which is the gate. Raise a floor when a change raises the number; never lower
    // one to make a red run green, and never add a file to the exclusions to get a green run.
    coverage: {
      provider: "v8",
      reporter: ["text"],
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/generated/**", "src/testing/**", "src/**/*.test.{ts,tsx}", "src/main.tsx", "src/**/*.d.ts"],
      thresholds: { statements: 87, branches: 81, functions: 87, lines: 90 },
    },
  },
});
