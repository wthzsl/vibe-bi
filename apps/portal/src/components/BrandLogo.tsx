/**
 * 品牌标记：单一蓝色渐变的圆润 V + 数据点，深色/亮色页面共用。
 */
import { useId } from "react";

import { BRAND } from "../theme/tokens";

export function BrandLogo({ size = 22 }: { size?: number }) {
  const gradientId = `vb-brand-${useId().replace(/:/g, "")}`;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 36 36"
      aria-hidden="true"
      style={{ display: "block", flex: "none" }}
    >
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor={BRAND.from} />
          <stop offset="1" stopColor={BRAND.to} />
        </linearGradient>
      </defs>
      <path
        d="M7.5 9 18 28 27.6 12"
        fill="none"
        stroke={`url(#${gradientId})`}
        strokeWidth="6.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="32" cy="6.6" r="3.1" fill={`url(#${gradientId})`} />
    </svg>
  );
}
