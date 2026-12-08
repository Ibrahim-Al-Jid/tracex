import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ErrorNotice } from "./error-notice";

describe("ErrorNotice", () => {
  it("interrupts for the result of something the reader did", () => {
    render(<ErrorNotice message="Use at most 120 characters." id="rename-project-error" className="mt-1 text-xs" />);
    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent("Use at most 120 characters.");
    expect(notice).toHaveAttribute("id", "rename-project-error");
    expect(notice).toHaveClass("mt-1", "text-xs", "text-danger");
    expect(notice).not.toHaveAttribute("aria-live");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("waits its turn for the state the page arrived in", () => {
    render(<ErrorNotice live="status" tone="muted" message="This finding does not exist." />);
    const notice = screen.getByRole("status");
    expect(notice).toHaveAttribute("aria-live", "polite");
    expect(notice).toHaveClass("text-fg-muted");
    expect(notice).not.toHaveClass("text-danger");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("draws the banner shape when a screen has a retry to offer", async () => {
    const onRetry = vi.fn();
    render(<ErrorNotice variant="banner" className="mt-4" message="The reviews could not be loaded." onRetry={onRetry} />);
    expect(screen.getByRole("alert")).toHaveClass("mt-4", "bg-danger-soft");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("keeps a banner that is a state out of the interrupting region too", () => {
    render(<ErrorNotice variant="banner" live="status" message="The review is still running." />);
    expect(screen.getByRole("status")).toHaveAttribute("aria-live", "polite");
  });
});
