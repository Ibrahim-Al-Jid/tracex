// Two messages in this app were written for a reader and were thrown as plain Errors, which the display formatter now
// generalises. They are marked SafeDisplayError so the sentence reaches the screen; this checks both paths.
import { describe, expect, it } from "vitest";
import { useUploadArchive } from "../../intake/archive/hooks";
import { ApiClient } from "../../../shared/api/client";
import { describeDisplayError, SafeDisplayError } from "../../../shared/utilities/errors";
import { exportReportPdf } from "./api";

describe("messages written for a reader", () => {
  it("keeps the PDF sentence when the server answers with something that is not a PDF", async () => {
    // A client whose document read answers text: the type check in exportReportPdf is what a wrong answer trips.
    const client = { getDocument: async () => new Blob(["not a pdf"], { type: "text/plain" }) } as unknown as ApiClient;
    const error = await exportReportPdf(client, "p1", "s1").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(SafeDisplayError);
    expect(describeDisplayError(error)).toBe("The server answered with something that is not a PDF.");
  });

  it("keeps the choose-a-project sentence as a message written to be read", () => {
    // A source guard rather than a path test: the upload hook needs the session context, so the sentence is checked where
    // it is thrown. It is here because the display formatter generalises a plain Error, and this one is meant for a reader.
    const source = String(useUploadArchive);
    expect(source).toContain("SafeDisplayError");
    expect(source).toContain("Choose a project before uploading");
    expect(source).not.toContain('new Error("Choose a project before uploading');
  });
});
