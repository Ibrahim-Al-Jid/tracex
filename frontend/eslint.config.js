import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "src/generated/schema.d.ts"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["src/shared/**/*.{ts,tsx}", "src/design-system/**/*.{ts,tsx}"],
    ignores: ["**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-imports": ["error", {
        patterns: [{ group: ["**/app/**", "**/modules/**"], message: "Keep reusable code independent of the application and product modules." }],
      }],
    },
  },
  {
    files: ["src/app/**/*.{ts,tsx}", "src/modules/**/*.{ts,tsx}"],
    ignores: ["**/*.test.{ts,tsx}", "src/modules/authentication/api.ts"],
    rules: {
      "no-restricted-imports": ["error", {
        patterns: [{
          group: ["**/modules/*/*", "@/modules/*/*"],
          message: "Reach another module through its index.ts, not into its files.",
        }],
      }],
    },
  },
  {
    // The router mounts pages, so it is the one place that names a page file: a lazy route has to point at the
    // page itself, or the module's whole surface would be pulled into the chunk that asked for one screen.
    files: ["src/app/router/**/*.{ts,tsx}"],
    rules: { "no-restricted-imports": "off" },
  },
  {
    files: ["src/app/**/*.{ts,tsx}", "src/modules/**/*.{ts,tsx}"],
    ignores: ["**/*.test.{ts,tsx}", "src/modules/authentication/api.ts", "src/app/router/**"],
    rules: {
      "no-restricted-globals": ["error",
        { name: "fetch", message: "Use the session-scoped ApiClient from the endpoint owner." },
        { name: "XMLHttpRequest", message: "Use the shared upload transport." },
      ],
      "no-restricted-properties": ["error", { property: "fetch", message: "Use the session-scoped ApiClient from the endpoint owner." }],
    },
  },
);
