import { ApiError } from "../api/errors";
import { cn } from "./utils";
import { formatDate } from "./date";
import { sha256Hex } from "./digest";
import { describeDisplayError } from "./errors";
import { formatBytes, MAX_ARCHIVE_BYTES, validateArchive } from "../../modules/intake/validation/upload-validation";

const fileOf = (name: string, size: number) => {
  const f = new File(["x"], name);
  Object.defineProperty(f, "size", { value: size });
  return f;
};

describe("validateArchive (B7)", () => {
  it("accepts a .zip of ordinary size, whatever the case of the extension", () => {
    expect(validateArchive(fileOf("src.zip", 10))).toBeNull();
    expect(validateArchive(fileOf("SRC.ZIP", 10))).toBeNull();
  });

  it("accepts an archive of exactly the maximum size and rejects one byte more", () => {
    expect(validateArchive(fileOf("a.zip", MAX_ARCHIVE_BYTES))).toBeNull();
    expect(validateArchive(fileOf("a.zip", MAX_ARCHIVE_BYTES + 1))).toMatch(/larger than 50 MiB/);
  });

  it("rejects an empty file and anything that is not a .zip", () => {
    expect(validateArchive(fileOf("a.zip", 0))).toBe("This file is empty.");
    expect(validateArchive(fileOf("a.tar.gz", 10))).toMatch(/Upload a .zip archive/);
    expect(validateArchive(fileOf("zip", 10))).toMatch(/Upload a .zip archive/);
    expect(validateArchive(fileOf("a.zip.txt", 10))).toMatch(/Upload a .zip archive/);
  });

  it("checks the extension before the size, so a large non-zip names the real problem", () => {
    expect(validateArchive(fileOf("a.txt", MAX_ARCHIVE_BYTES + 1))).toMatch(/Upload a .zip archive/);
  });
});

describe("formatBytes (B7)", () => {
  it("switches unit at 1 KB and 1 MB", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(1023)).toBe("1023 B");
    expect(formatBytes(1024)).toBe("1.0 KB");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(1024 * 1024)).toBe("1.0 MB");
    expect(formatBytes(MAX_ARCHIVE_BYTES)).toBe("50.0 MB");
  });
});

describe("formatDate (B7)", () => {
  it("renders a day, a short month and a year, independent of the browser locale", () => {
    expect(formatDate("2026-12-04T12:00:00Z")).toBe("04 Dec 2026");
  });

  it("says unknown date for text that is not a date, and for an empty string", () => {
    expect(formatDate("not a date")).toBe("unknown date");
    expect(formatDate("")).toBe("unknown date");
  });
});

describe("describeDisplayError (B7)", () => {
  it("shows the server's message and its request reference", () => {
    expect(describeDisplayError(new ApiError(409, "conflict", "That name is taken.", "req-7", false))).toBe("That name is taken. (ref req-7)");
  });

  it("leaves the reference out when the server sent none", () => {
    // "ref n/a" reads as a reference and sends a reader looking for an id that does not exist.
    const error = new ApiError(500, "internal_error", "Something failed.", null, true);
    expect(describeDisplayError(error)).toBe("Something failed.");
  });

  it("generalises anything a screen was not told to print", () => {
    // A screen prints the API's message, or one this application wrote to be read. A runtime Error's text can carry a
    // module path or a host, so it is generalised here and kept in describeError for the log.
    expect(describeDisplayError(new Error("Failed to fetch dynamically imported module: http://h/src/x.tsx"))).toBe(
      "Something went wrong.",
    );
    expect(describeDisplayError("boom")).toBe("Something went wrong.");
    expect(describeDisplayError(undefined)).toBe("Something went wrong.");
  });
});

describe("sha256Hex (B7)", () => {
  it("matches the published digests of the empty input and of 'abc'", async () => {
    expect(await sha256Hex(new Blob([]))).toBe("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    expect(await sha256Hex(new Blob(["abc"]))).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });
});

describe("cn (B7)", () => {
  it("lets the later Tailwind class win and drops falsy values", () => {
    expect(cn("p-2", false, undefined, "p-4")).toBe("p-4");
    expect(cn("text-xs", { hidden: false, block: true })).toBe("text-xs block");
  });
});
