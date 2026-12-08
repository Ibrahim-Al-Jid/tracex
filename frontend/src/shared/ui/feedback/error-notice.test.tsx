import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ErrorNotice } from "./error-notice";

describe("ErrorNotice", () => {
  it("announces the message as one block", () => {
    render(<ErrorNotice message="The reviews could not be loaded." />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("The reviews could not be loaded.");
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("offers the retry only when there is something to retry", async () => {
    const onRetry = vi.fn();
    render(<ErrorNotice message="The reviews could not be loaded." onRetry={onRetry} />);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("keeps the caller's spacing beside the shared shape", () => {
    render(<ErrorNotice message="Failed." className="mt-6" />);
    expect(screen.getByRole("alert")).toHaveClass("mt-6", "bg-danger-soft");
  });
});
