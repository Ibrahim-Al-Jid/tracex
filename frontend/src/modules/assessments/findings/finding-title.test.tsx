import { render, screen } from "@testing-library/react";
import { FindingTitle } from "./FindingTitle";

describe("FindingTitle", () => {
  it("leads with the rule's own name", () => {
    render(<FindingTitle weaknessId="WK-001" />);
    expect(screen.getByText("Session cookie without the Secure attribute")).toBeInTheDocument();
  });

  it("shows a code this build does not know as the code, labeled, rather than inventing a name", () => {
    render(<FindingTitle weaknessId="WK-999" />);
    expect(screen.getByText("WK-999")).toBeInTheDocument();
    expect(screen.getByText("(no name recorded in this build)")).toBeInTheDocument();
  });
});
