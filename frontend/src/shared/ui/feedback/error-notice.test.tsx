import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ErrorNotice } from "./error-notice";

describe("ErrorNotice", () => {
  it("announces an inline failure as one line", () => {
    render(<ErrorNotice message="Use at most 120 characters." id="rename-project-error" className="mt-1 text-xs" />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Use at most 120 characters.");
    expect(alert).toHaveAttribute("id", "rename-project-error");
    expect(alert).toHaveClass("mt-1", "text-xs", "text-danger");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("draws the banner shape when a screen has a retry to offer", async () => {
    const onRetry = vi.fn();
    render(<ErrorNotice variant="banner" className="mt-4" message="The reviews could not be loaded." onRetry={onRetry} />);
    expect(screen.getByRole("alert")).toHaveClass("mt-4", "bg-danger-soft");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("keeps a state that is not an error out of the danger colour", () => {
    render(<ErrorNotice tone="muted" message="This finding does not exist." />);
    expect(screen.getByRole("alert")).toHaveClass("text-fg-muted");
    expect(screen.getByRole("alert")).not.toHaveClass("text-danger");
  });
});
