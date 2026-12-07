export function BrandMark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false" className="shrink-0">
      <path d="M12 2.5 20 5.6v6.1c0 4.6-3.2 8.2-8 9.8-4.8-1.6-8-5.2-8-9.8V5.6L12 2.5Z" fill="var(--color-accent-strong)" />
      <path d="m8.4 12.1 2.6 2.6 4.7-5" fill="none" stroke="var(--color-accent-fg)" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
