import { render, screen } from "@testing-library/react";
import { LoadingBlock } from "./loading-block";

describe("a block that loads", () => {
  it("announces itself to a screen reader and shows the shape, not the word Loading", () => {
    const { container } = render(<LoadingBlock label="Loading the scans…" rows={3} />);

    const status = screen.getByText("Loading the scans…");
    expect(status).toHaveAttribute("role", "status");
    // The shape is what a sighted reader sees, so it is hidden from the reader who has the sentence.
    const shape = container.querySelector("[aria-hidden='true']");
    expect(shape).not.toBeNull();
    expect(shape?.children).toHaveLength(4);
    expect(container.querySelector("[aria-busy='true']")).not.toBeNull();
    // The bare word the plan replaces: the sentence above is the only loading text on the block.
    expect(screen.queryByText("Loading…")).toBeNull();
  });
});
