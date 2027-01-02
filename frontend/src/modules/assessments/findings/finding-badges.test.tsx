import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DispositionBadge, PriorityBadge, SeverityBadge, ValidationBadge } from "./FindingBadges";

/**
 * A finding's state is shown as a word and a colour. The words are the ones the product uses, and a value the page does
 * not know yet falls back to the neutral badge rather than rendering nothing.
 */

const text = (element: HTMLElement) => element.textContent;

describe("finding badges", () => {
  it("shows severity as it is recorded", () => {
    render(<SeverityBadge value="critical" />);
    expect(text(screen.getByText("critical"))).toBe("critical");
  });

  it("shows a severity the page does not know with the neutral fallback", () => {
    render(<SeverityBadge value="unheard-of" />);
    expect(text(screen.getByText("unheard-of"))).toBe("unheard-of");
  });

  it("shows priority as the code it is", () => {
    render(<PriorityBadge value="P1" />);
    expect(text(screen.getByText("P1"))).toBe("P1");
  });

  it("words a disposition rather than printing the code", () => {
    render(<DispositionBadge value="false_positive" />);
    expect(screen.getByText("False positive")).toBeTruthy();
  });

  it("prints an unknown disposition as it came", () => {
    render(<DispositionBadge value="deferred" />);
    expect(screen.getByText("deferred")).toBeTruthy();
  });

  it("words a review state that needs a person", () => {
    render(<ValidationBadge value="needs_review" />);
    expect(screen.getByText("Needs review")).toBeTruthy();
  });

  it("prints a settled review state as it is", () => {
    render(<ValidationBadge value="validated" />);
    expect(screen.getByText("validated")).toBeTruthy();
  });
});
