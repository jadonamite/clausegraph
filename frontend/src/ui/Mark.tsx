// A clause marker: a filled section node with three lines of text beside it.
export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true">
      <circle cx="9" cy="10" r="5" fill="var(--accent)" />
      <rect x="17" y="8" width="12" height="3" rx="1.5" fill="currentColor" />
      <rect x="3" y="18" width="26" height="3" rx="1.5" fill="currentColor" />
      <rect x="3" y="25" width="18" height="3" rx="1.5" fill="currentColor" opacity="0.55" />
    </svg>
  );
}
