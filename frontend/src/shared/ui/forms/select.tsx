import type { SelectHTMLAttributes } from "react";

/**
 * The one select in the app.
 *
 * Three different select controls lived in the tree: a HeroUI `Select` on the projects screen, a raw `<select>` on the
 * findings filters and a fourth style in the asset declarations, each with its own height, radius and focus ring. The
 * design system already has the vocabulary for this control (`tx-native-select` in `workspace-primitives.css`), so this
 * wraps a native `<select>` in it and fixes one control height and one text size. A native control is deliberate: it
 * keeps the platform's keyboard behaviour, its own popup and its own accessibility contract, which a listbox rebuilt in
 * JavaScript has to re-earn.
 */
export function Select({ className = "", ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={`tx-native-select h-9 px-2 text-sm ${className}`.trim()} />;
}
