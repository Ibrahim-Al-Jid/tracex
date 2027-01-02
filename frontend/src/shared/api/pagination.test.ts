import { describe, expect, it } from "vitest";
import { PAGE_CAP, readUpTo } from "./pagination";

/** A page of rows, and the cursor that reaches the next one. */
const pages = (count: number) => {
  const asked: (string | null)[] = [];
  const fetchPage = async (cursor: string | null) => {
    asked.push(cursor);
    const index = cursor === null ? 0 : Number(cursor);
    return { items: [`row-${index}`], next_cursor: index + 1 < count ? String(index + 1) : null };
  };
  return { fetchPage, asked };
};

describe("readUpTo", () => {
  it("reads every page while the answer keeps offering one", async () => {
    const { fetchPage, asked } = pages(3);
    const { items, truncated } = await readUpTo(fetchPage);
    expect(items).toEqual(["row-0", "row-1", "row-2"]);
    expect(truncated).toBe(false);
    expect(asked).toEqual([null, "1", "2"]);
  });

  it("stops at the cap and says it left rows behind", async () => {
    const { fetchPage, asked } = pages(PAGE_CAP + 5);
    const { items, truncated } = await readUpTo(fetchPage);
    expect(items).toHaveLength(PAGE_CAP);
    expect(truncated).toBe(true);
    expect(asked).toHaveLength(PAGE_CAP);
  });

  it("takes a cap of its own", async () => {
    const { fetchPage } = pages(10);
    const { items, truncated } = await readUpTo(fetchPage, 2);
    expect(items).toEqual(["row-0", "row-1"]);
    expect(truncated).toBe(true);
  });

  it("refuses a server that answers the same cursor twice instead of looping", async () => {
    const fetchPage = async () => ({ items: ["row"], next_cursor: "same" });
    await expect(readUpTo(fetchPage)).rejects.toThrow(/same page twice/);
  });
});
