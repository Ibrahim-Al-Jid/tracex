export function BrandMark({ size = 36, className = "" }: { size?: number; className?: string }) {
  return (
    <img src="/images/tracex-neon-logo-transparent.webp" width={Math.round(size * 1.5)} height={size} alt="TraceX"
      className={`shrink-0 object-contain ${className}`} />
  );
}
