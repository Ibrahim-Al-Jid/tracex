// A boundary around one section, so a screen whose results throw still keeps its heading, its breadcrumb and its own
// actions. The route's error element would replace the whole page; a reader who can still navigate away does better than
// one who is handed a full-page error for a panel.
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "../forms/button";
import { ErrorNotice } from "./error-notice";
import { describeBoundaryError } from "../../utilities/errors";

type Props = { children: ReactNode; label: string };
/** `caught` rather than a null sentinel: a child that throws null is still a failure, and null would read as "fine". */
type State = { caught: boolean; error: unknown };

export class SectionBoundary extends Component<Props, State> {
  state: State = { caught: false, error: null };

  static getDerivedStateFromError(error: unknown): State {
    return { caught: true, error };
  }

  componentDidCatch(error: unknown, info: ErrorInfo): void {
    // The browser console is where a render failure is read during development; the reader gets the message and a way
    // to try again, and the page around this section keeps working.
    console.error(`${this.props.label} failed to render`, error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.caught) return this.props.children;
    // Only a message written to be read, or the server's own, reaches the screen; the details went to the console above.
    const { message, reference } = describeBoundaryError(this.state.error);
    return (
      <div className="mt-4">
        <ErrorNotice variant="banner" message={`${this.props.label} could not be shown. ${message}`} />
        {reference !== null && (
          <p className="mt-2 text-xs text-fg-subtle">Reference <span className="font-mono break-all">{reference}</span></p>
        )}
        <Button className="mt-3" size="sm" variant="outline" onClick={() => this.setState({ caught: false, error: null })}>
          Try again
        </Button>
      </div>
    );
  }
}
