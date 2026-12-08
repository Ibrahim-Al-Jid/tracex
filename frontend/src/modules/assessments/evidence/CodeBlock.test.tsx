import { render, screen } from "@testing-library/react";
import { CodeBlock } from "./CodeBlock";

/** A block as the report body stores one: four lines, the finding's own two marked. */
const block = {
  path: "server/app.js",
  start_line: 2,
  end_line: 5,
  digest: "c".repeat(64),
  masked_lines: 0,
  verification: "digest_verified",
  lines: [
    { number: 2, text: "const session = require('./session');", offending: false },
    { number: 3, text: "app.use(session({", offending: true },
    { number: 4, text: "  cookie: { httpOnly: false },", offending: true },
    { number: 5, text: "}));", offending: false },
  ],
};

describe("the code block a review kept", () => {
  it("shows the stored lines with their numbers, and marks the finding's own", () => {
    const { container } = render(<CodeBlock snippet={block} status="shown" />);

    expect(screen.getByText("server/app.js")).toBeInTheDocument();
    expect(screen.getByText("lines 2-5")).toBeInTheDocument();
    expect(screen.getByText("digest-verified against the scan")).toBeInTheDocument();
    // Rendered as stored, including its indentation, so the matcher trims only what the DOM normalises.
    for (const line of block.lines) expect(screen.getByText(line.text.trim())).toBeInTheDocument();

    const marked = container.querySelectorAll('[data-offending="true"]');
    expect(marked).toHaveLength(2);
    expect(Array.from(marked).map((el) => el.textContent)).toEqual([
      expect.stringContaining("app.use(session({"),
      expect.stringContaining("cookie: { httpOnly: false },"),
    ]);
    // Said for a reader who cannot see the highlight.
    expect(screen.getAllByText("This line is part of the finding.")).toHaveLength(2);
  });

  it("says a finding with no line range has no block, in those words and no others", () => {
    render(<CodeBlock snippet={null} status="no_line_locator" />);

    expect(screen.getByText(/has no line range, so the report kept no code/)).toBeInTheDocument();
    expect(screen.queryByText(/reached its limit/)).toBeNull();
    expect(screen.queryByText(/no longer hashes/)).toBeNull();
  });

  it("says a block left out for the report's size limit is left out, not missing", () => {
    // Synthetic: no recorded run has reached the 20,000-character budget, so this state is asserted from the writer's
    // vocabulary and not from an observed report.
    render(<CodeBlock snippet={null} status="size_cap" />);

    expect(screen.getByText(/reached its limit for code blocks, so this one was left out/)).toBeInTheDocument();
    expect(screen.queryByText(/has no line range/)).toBeNull();
    expect(screen.queryByText(/no longer hashes/)).toBeNull();
  });

  it("says a block the digest no longer proves is withheld rather than shown", () => {
    render(<CodeBlock snippet={null} status="digest_mismatch" />);

    expect(screen.getByText(/no longer hashes to what the scan recorded/)).toBeInTheDocument();
    expect(screen.queryByText(/has no line range/)).toBeNull();
    expect(screen.queryByText(/reached its limit/)).toBeNull();
  });

  it("prints a reason it does not know as it came, rather than inventing one", () => {
    render(<CodeBlock snippet={null} status="something_new" />);

    expect(screen.getByText(/recorded "something_new" for this block/)).toBeInTheDocument();
    expect(screen.getByText("something_new")).toBeInTheDocument();
  });

  it("says how many lines had secrets masked instead of leaving a gap", () => {
    // Synthetic: masking is proved for the shapes it knows, but no recorded run has had a secret inside a block.
    render(<CodeBlock snippet={{ ...block, masked_lines: 1 }} status="shown" />);

    expect(screen.getByText(/1 line had secrets masked before it was stored/)).toBeInTheDocument();
  });

  it("withholds a block without the report's digest proof", () => {
    render(<CodeBlock snippet={{ ...block, verification: "unknown" }} status="shown" />);
    expect(screen.getByText(/could not verify the block/)).toBeInTheDocument();
    expect(screen.queryByText("server/app.js")).not.toBeInTheDocument();
  });

  it("renders a verified line that looks like markup as literal text", () => {
    const text = "<span data-synthetic=1>sample</span>";
    const { container } = render(<CodeBlock snippet={{ ...block, lines: [{ number: 2, text, offending: false }] }} status="shown" />);
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(container.querySelector("[data-synthetic]")).toBeNull();
  });
});
