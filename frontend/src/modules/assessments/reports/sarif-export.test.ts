// The SARIF control's download path: the bytes the route sent, under the name the route asked for. Nothing here parses
// the body, so these assertions are about what reached the save and what a failure keeps, not about the document.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "../../authentication/api";
import { exportReportSarif } from "./api";

const saveDocument = vi.hoisted(() => vi.fn());

vi.mock("../../../shared/api/download", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../shared/api/download")>();
  return { ...actual, saveDocument: (blob: Blob, filename: string) => saveDocument(blob, filename) };
});

const DOCUMENT = '{"version":"2.1.0","runs":[]}';

function clientWith(response: Response) {
  const fetch = vi.fn().mockResolvedValue(response);
  return { client: createApiClient(fetch as unknown as typeof globalThis.fetch), fetch };
}

const sarif = (headers: Record<string, string> = {}) =>
  new Response(DOCUMENT, { status: 200, headers: { "Content-Type": "application/sarif+json", ...headers } });

beforeEach(() => {
  saveDocument.mockClear();
});

describe("the SARIF export", () => {
  it("asks this review's route for SARIF, and saves the bytes under the name the server gave", async () => {
    const { client, fetch } = clientWith(sarif({ "Content-Disposition": 'attachment; filename="tracex-r-42.sarif"' }));

    await exportReportSarif(client, "p 1", "s/1");

    const [path, init] = fetch.mock.calls[0]!;
    expect(path).toBe("/v1/projects/p%201/scans/s%2F1/report.sarif");
    expect((init as RequestInit).headers).toEqual({ Accept: "application/sarif+json" });
    const [blob, filename] = saveDocument.mock.calls[0]!;
    expect(filename).toBe("tracex-r-42.sarif");
    // The bytes, unchanged: the file a reader gets is the one the route served.
    expect(await (blob as Blob).text()).toBe(DOCUMENT);
  });

  it("names the file after the review when the server sends no name", async () => {
    // The header is optional in the contract, so its absence is not a failure and the file is still named sensibly.
    const { client } = clientWith(sarif());

    await exportReportSarif(client, "p1", "s/1");

    expect(saveDocument.mock.calls[0]![1]).toBe("tracex-s_1.sarif");
  });

  it("refuses to save something the server did not send as SARIF", async () => {
    const { client } = clientWith(new Response("<html>gateway</html>", { status: 200, headers: { "Content-Type": "text/html" } }));

    await expect(exportReportSarif(client, "p1", "s1"))
      .rejects.toThrow("The server answered with something that is not a SARIF document.");
    expect(saveDocument).not.toHaveBeenCalled();
  });

  it("keeps the server's status, code, message and request id when the scan has no report", async () => {
    const { client } = clientWith(new Response(
      JSON.stringify({ code: "no_report", message: "This scan finished without a report.", request_id: "req-4" }),
      { status: 409, headers: { "Content-Type": "application/json" } },
    ));

    const error = await exportReportSarif(client, "p1", "s1").catch((e: unknown) => e);

    expect(error).toMatchObject({
      name: "ApiError", status: 409, code: "no_report",
      message: "This scan finished without a report.", requestId: "req-4",
    });
    expect(saveDocument).not.toHaveBeenCalled();
  });

  it("keeps the server's message when the project or the review is not the caller's to see", async () => {
    // Neither 404 nor 409 is in the operation's declared responses; the error is read from what the server sent.
    const { client } = clientWith(new Response(
      JSON.stringify({ code: "not_found", message: "No such review.", request_id: "req-7" }),
      { status: 404, headers: { "Content-Type": "application/json" } },
    ));

    const error = await exportReportSarif(client, "p1", "s1").catch((e: unknown) => e);

    expect(error).toMatchObject({ status: 404, code: "not_found", message: "No such review.", requestId: "req-7" });
  });
});
