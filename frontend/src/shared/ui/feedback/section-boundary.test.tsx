import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SectionBoundary } from "./section-boundary";

function Boom(): never {
  throw new Error("The section could not read its report.");
}

describe("a section boundary", () => {
  it("keeps the page around a section that throws, and says what failed", () => {
    // React logs the caught error; the test is about what the reader sees, not about the console.
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <div>
        <h1>Review results</h1>
        <SectionBoundary label="The results of this review">
          <Boom />
        </SectionBoundary>
      </div>,
    );
    // The heading outside the boundary is still there: one broken panel does not replace the screen.
    expect(screen.getByRole("heading", { name: "Review results" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("The results of this review could not be shown.");
    // A boundary does not print an arbitrary runtime message: the details go to the console, the screen gets a sentence.
    expect(screen.getByRole("alert")).toHaveTextContent("This part of the page could not be shown.");
    expect(screen.getByRole("alert")).not.toHaveTextContent("The section could not read its report.");
    expect(quiet).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    quiet.mockRestore();
  });

  it("renders its children when nothing throws", () => {
    render(
      <SectionBoundary label="The results of this review">
        <p>The findings</p>
      </SectionBoundary>,
    );
    expect(screen.getByText("The findings")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("lets a reader try the section again after a failure", async () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    let shouldThrow = true;
    function Sometimes() {
      if (shouldThrow) throw new Error("first render failed");
      return <p>The findings</p>;
    }
    render(
      <SectionBoundary label="The results of this review">
        <Sometimes />
      </SectionBoundary>,
    );
    shouldThrow = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The findings")).toBeInTheDocument();
    quiet.mockRestore();
  });
});
