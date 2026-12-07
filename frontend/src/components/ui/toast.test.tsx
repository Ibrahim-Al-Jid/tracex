import { act, fireEvent, render, screen } from "@testing-library/react";
import { ToastProvider, useToast } from "./toast";

function Announce({ withAction = false }: { withAction?: boolean }) {
  const toast = useToast();
  return (
    <button
      type="button"
      onClick={() =>
        toast.show({
          message: "Finding accepted.",
          action: withAction ? { label: "Undo", run: () => { run(); } } : undefined,
        })
      }
    >
      Do it
    </button>
  );
}
const run = vi.fn();

describe("toast", () => {
  beforeEach(() => {
    run.mockClear();
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  it("says what happened, runs its action, and goes once the action was taken", () => {
    render(
      <ToastProvider>
        <Announce withAction />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Do it" }));
    expect(screen.getByRole("status")).toHaveTextContent("Finding accepted.");

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(run).toHaveBeenCalledTimes(1);
    // The toast goes with the action it offered: there is nothing left to undo.
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("goes by itself, so a screen is never left with a message nobody dismissed", () => {
    render(
      <ToastProvider>
        <Announce />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Do it" }));
    expect(screen.getByRole("status")).toBeInTheDocument();

    act(() => { vi.advanceTimersByTime(8000); });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("can be dismissed by hand, and the timer it left behind runs nothing", () => {
    render(
      <ToastProvider>
        <Announce withAction />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Do it" }));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    act(() => { vi.advanceTimersByTime(8000); });
    expect(run).not.toHaveBeenCalled();
  });
});
