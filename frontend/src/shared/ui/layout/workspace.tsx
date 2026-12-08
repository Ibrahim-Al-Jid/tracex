import type { ReactNode } from "react";
import "./workspace.css";

/**
 * The workspace: the thing you are reading, and the facts that are not the page.
 *
 * From 1200px the context rail is 380px and sits beside the main column; below that it becomes a strip above the
 * content, because a 380px column and a readable column do not fit in the same width. The rail is optional: a screen
 * with nothing to put beside its content is one column and says so.
 *
 * The rail comes after the content in the document in both shapes, so a reader moving by keyboard reaches the page
 * before its facts, and a screen reader hears the page first. What changes below 1200px is only where it sits.
 */
export function Workspace({ rail, children }: { rail?: ReactNode; children: ReactNode }) {
  return (
    <div className="tx-workspace" data-rail={rail === undefined ? "none" : "yes"}>
      <div className="tx-workspace-main">{children}</div>
      {rail !== undefined && (
        <aside className="tx-context-rail" aria-label="Project context">
          {rail}
        </aside>
      )}
    </div>
  );
}
