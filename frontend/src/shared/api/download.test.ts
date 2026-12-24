import { describe, expect, it } from "vitest";
import { filenameFromDisposition } from "./download";

describe("the name a download header asks for", () => {
  it("reads the quoted name the report routes send", () => {
    expect(filenameFromDisposition('attachment; filename="tracex-r-42.sarif"')).toBe("tracex-r-42.sarif");
  });

  it("reads a name the header leaves unquoted", () => {
    expect(filenameFromDisposition("attachment; filename=tracex-r-42.sarif")).toBe("tracex-r-42.sarif");
  });

  it("prefers the extended name when the header carries both", () => {
    // The PDF route sends both forms: an ASCII name for any client, and the project's own name beside it.
    const header = `attachment; filename="tracex-report.pdf"; filename*=UTF-8''tracex-%D8%AA%D9%82%D8%B1%D9%8A%D8%B1.pdf`;
    expect(filenameFromDisposition(header)).toBe("tracex-تقرير.pdf");
  });

  it("says nothing when the header is absent, or names nothing", () => {
    expect(filenameFromDisposition(null)).toBeNull();
    expect(filenameFromDisposition("attachment")).toBeNull();
    expect(filenameFromDisposition('attachment; filename=""')).toBeNull();
    expect(filenameFromDisposition("attachment; filename*=UTF-8''")).toBeNull();
  });

  it("keeps the last segment of a name that carries a path", () => {
    // A name is a name to save under, not a place to write.
    expect(filenameFromDisposition('attachment; filename="../../etc/passwd"')).toBe("passwd");
  });

  it("falls back to the ASCII name when the extended one does not decode", () => {
    expect(filenameFromDisposition("attachment; filename=\"tracex.sarif\"; filename*=UTF-8''tracex-%ZZ.sarif"))
      .toBe("tracex.sarif");
  });
});
