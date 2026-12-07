import { readdirSync, readFileSync } from "node:fs";

/**
 * Icons come in three sizes: 14 inside dense rows and buttons, 16 as the default beside a label, and 20 for a
 * section or an empty state. Any other number makes two icons that sit next to each other look like a mistake,
 * so this test reads the source and fails when a fourth size appears.
 *
 * BrandMark is the logo, not an icon: it scales with the wordmark beside it and keeps its own sizes.
 */
const SCALE = new Set([14, 16, 20]);
const LOGO = "BrandMark";

// Directories under src carry no dot in their name, so a dotted entry is a file.
const sources = (dir: string): string[] =>
  readdirSync(dir).flatMap((entry) => {
    if (!entry.includes(".")) return sources(`${dir}/${entry}`);
    return /\.tsx$/.test(entry) ? [`${dir}/${entry}`] : [];
  });

const sizeProps = () => {
  const found: { file: string; line: number; size: number; element: string }[] = [];
  for (const file of sources(`${process.cwd()}/src`)) {
    readFileSync(file, "utf8")
      .split("\n")
      .forEach((text, index) => {
        for (const match of text.matchAll(/<([A-Z]\w*)[^>]*?\bsize=\{(\d+)\}/g)) {
          const element = match[1] ?? "";
          found.push({ file, line: index + 1, size: Number(match[2]), element });
        }
      });
  }
  return found;
};

describe("the icon size scale", () => {
  it("finds icons in the source, so a moved directory fails loudly", () => {
    expect(sizeProps().length).toBeGreaterThan(50);
  });

  it("uses only the three sizes, apart from the logo", () => {
    const strays = sizeProps().filter((icon) => icon.element !== LOGO && !SCALE.has(icon.size));
    expect(
      strays.map((icon) => `${icon.file}:${icon.line} <${icon.element} size={${icon.size}}>`),
      "icons outside 14/16/20",
    ).toEqual([]);
  });
});
