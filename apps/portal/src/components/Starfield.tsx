/**
 * 星空画布：确定性伪随机星点，静态 SVG（无动画），铺满父容器。
 * 颜色走 --vb-star / --vb-star-accent，随明暗主题切换。
 */

const VIEW_W = 1600;
const VIEW_H = 900;

interface Star {
  x: number;
  y: number;
  r: number;
  o: number;
  accent: boolean;
}

function mulberry32(seed: number): () => number {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const STARS: Star[] = (() => {
  const random = mulberry32(20261210);
  const stars: Star[] = [];
  for (let i = 0; i < 170; i += 1) {
    const accent = i % 21 === 0;
    stars.push({
      x: Math.round(random() * VIEW_W * 10) / 10,
      y: Math.round(random() * VIEW_H * 10) / 10,
      r: accent ? 1.8 + random() * 0.8 : 0.7 + random() * 1.1,
      o: accent ? 0.9 : 0.25 + random() * 0.65,
      accent,
    });
  }
  return stars;
})();

export function Starfield() {
  return (
    <svg
      aria-hidden="true"
      viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
      preserveAspectRatio="xMidYMid slice"
      style={{
        position: "absolute",
        inset: 0,
        width: "100%",
        height: "100%",
        pointerEvents: "none",
      }}
    >
      {STARS.map((star, index) => (
        <circle
          key={index}
          cx={star.x}
          cy={star.y}
          r={star.r}
          fill={star.accent ? "var(--vb-star-accent)" : "var(--vb-star)"}
          opacity={star.o}
        />
      ))}
    </svg>
  );
}
