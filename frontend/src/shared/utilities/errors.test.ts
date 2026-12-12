import { describe, expect, it } from "vitest";
import { ApiError } from "../api/errors";
import { describeBoundaryError, describeDisplayError, describeError, SafeDisplayError } from "./errors";

describe("describeError", () => {
  it("keeps an ordinary Error's own message instead of replacing it", () => {
    // The message is the only thing that says what went wrong, so it is what a reader is shown.
    expect(describeError(new Error("The server answered with something that is not a PDF."))).toBe(
      "The server answered with something that is not a PDF.",
    );
  });

  it("keeps the server's message and its reference for an API error", () => {
    const error = new ApiError(409, "report_integrity", "Two blocks could not be proved.", "req-7", false);
    expect(describeError(error)).toBe("Two blocks could not be proved. (ref req-7)");
  });

  it("leaves the reference out when the server sent none", () => {
    // "ref n/a" is not a reference: it reads as one and sends a reader looking for an id that does not exist.
    const error = new ApiError(500, "internal_error", "Something failed.", null, true);
    expect(describeError(error)).toBe("Something failed.");
  });

  it("falls back to a general line for a value that is not an Error", () => {
    expect(describeError("nope")).toBe("Something went wrong.");
    expect(describeError(undefined)).toBe("Something went wrong.");
    // An Error with nothing to say has nothing to quote either.
    expect(describeError(new Error("   "))).toBe("Something went wrong.");
  });
});

describe("describeBoundaryError", () => {
  it("renders the server's own message for an API error, with its reference when there is one", () => {
    const error = new ApiError(409, "report_integrity", "Two blocks could not be proved.", "req-7", false);
    expect(describeBoundaryError(error)).toEqual({ message: "Two blocks could not be proved.", reference: "req-7" });
  });

  it("renders a message this application wrote to be read", () => {
    expect(describeBoundaryError(new SafeDisplayError("This screen needs a newer version."))).toEqual({
      message: "This screen needs a newer version.", reference: null,
    });
  });

  it("generalises a runtime message, which carries paths and hosts rather than a sentence", () => {
    // A failed dynamic import reads "Failed to fetch dynamically imported module: http://host/src/...".
    const error = new TypeError("Failed to fetch dynamically imported module: http://127.0.0.1:4173/src/x.tsx");
    expect(describeBoundaryError(error)).toEqual({ message: "This part of the page could not be shown.", reference: null });
  });
});

describe("describeDisplayError", () => {
  it("prints an API error's message and reference, and leaves the reference out when there is none", () => {
    expect(describeDisplayError(new ApiError(409, "report_integrity", "Two blocks could not be proved.", "req-7", false)))
      .toBe("Two blocks could not be proved. (ref req-7)");
    expect(describeDisplayError(new ApiError(500, "internal_error", "Something failed.", null, true)))
      .toBe("Something failed.");
  });

  it("prints a message written to be read, and nothing else", () => {
    expect(describeDisplayError(new SafeDisplayError("This screen needs a newer version.")))
      .toBe("This screen needs a newer version.");
    // A runtime TypeError is generalised: its text is not written for a reader.
    expect(describeDisplayError(new TypeError("x is not a function"))).toBe("Something went wrong.");
  });
});
