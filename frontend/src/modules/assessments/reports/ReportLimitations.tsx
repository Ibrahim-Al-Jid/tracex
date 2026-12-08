export function ReportLimitations({ limitations }: { limitations: readonly string[] }) {
  if (limitations.length === 0) return null;
  return (
    <ul aria-label="Limitations of this review" className="mt-2 list-disc space-y-1 pl-5 text-xs text-fg-muted">
      {limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}
    </ul>
  );
}
