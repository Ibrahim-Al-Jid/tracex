import type { ReactNode, Ref } from "react";

/**
 * The header of a page: its title, the line under the title, and the actions that belong to the page.
 * Every screen had its own copy of this block, so the title size and the padding drifted between them.
 */
export function PageHeader({
  title,
  titleId,
  titleRef,
  titleTabIndex,
  icon,
  meta,
  actions,
}: {
  title: ReactNode;
  titleId?: string;
  titleRef?: Ref<HTMLHeadingElement>;
  titleTabIndex?: number;
  icon?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="tx-page-header">
      {icon}
      <div className="tx-page-header-text">
        <h1 id={titleId} ref={titleRef} tabIndex={titleTabIndex} className="tx-page-title">
          {title}
        </h1>
        {meta !== undefined && meta !== false && <div className="tx-page-meta">{meta}</div>}
      </div>
      {actions !== undefined && actions !== false && <div className="tx-page-actions">{actions}</div>}
    </header>
  );
}
