"use client";

export function BrandLogo({ size = 30 }: { size?: number }) {
  return (
    /* eslint-disable-next-line @next/next/no-img-element */
    <img
      src="/logos/omnisearch.svg"
      alt="OmniSearch logo"
      width={size}
      height={size}
      style={{ display: "block", borderRadius: "9px" }}
    />
  );
}

interface ProviderLogoProps {
  id: string;
  name?: string;
  src?: string;
  large?: boolean;
  mini?: boolean;
}

export function ProviderLogo({ id, name, src, large = false, mini = false }: ProviderLogoProps) {
  const logoSrc = src || `/logos/${encodeURIComponent(id || "google")}.svg`;
  const cls = large ? "logo logo-lg" : mini ? "logo logo-xs" : "logo";
  return (
    <span className={cls} aria-hidden="true">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={logoSrc} alt={`${name || id} logo`} />
    </span>
  );
}
