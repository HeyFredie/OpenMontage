// Motion & atmosphere for the cinematic_ministry preset (Phase 3B1):
// parallax/drift for local stills, a warm-light overlay, seeded
// deterministic particles, and an animated lower third.
//
// Everything animates inside its fixed Sequence window — no timeline
// change, and every value is a pure function of (props, frame), so
// repeated renders are pixel-identical. Math.random is deliberately
// absent from this module.

import React from "react";
import { AbsoluteFill, Img, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

const clamp01 = (v: number | undefined, fallback = 0): number =>
  Math.max(0, Math.min(1, v ?? fallback));

// ---------------------------------------------------------------------------
// Parallax / slow drift for local stills
// ---------------------------------------------------------------------------

export const ParallaxStill: React.FC<{
  src: string;
  direction?: string;
  intensity?: number;
}> = ({ src, direction = "in", intensity = 0.12 }) => {
  const frame = useCurrentFrame();
  const { width, height, durationInFrames } = useVideoConfig();
  const i = clamp01(intensity);
  // Full-span progress: the last frame still moves — no end freeze.
  const progress = durationInFrames > 1 ? frame / (durationInFrames - 1) : 0;

  let scale = 1;
  let tx = 0;
  let ty = 0;
  if (i > 0) {
    const drift = 0.1 * i; // max travel as a fraction of the frame size
    const overscan = 1 + 2 * drift; // image always covers the frame edges
    scale = overscan;
    if (direction === "in") {
      scale = overscan * (1 + drift * progress);
    } else if (direction === "out") {
      scale = overscan * (1 + drift * (1 - progress));
    } else if (direction === "left") {
      tx = (0.5 - progress) * drift * width;
    } else if (direction === "right") {
      tx = (progress - 0.5) * drift * width;
    } else if (direction === "up") {
      ty = (0.5 - progress) * drift * height;
    } else if (direction === "down") {
      ty = (progress - 0.5) * drift * height;
    }
  }

  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      <Img
        src={src}
        style={{
          width: "100%",
          height: "100%",
          objectFit: "cover",
          // translate is listed first so it applies in screen pixels
          transform: `translate(${tx}px, ${ty}px) scale(${scale})`,
          willChange: "transform",
        }}
      />
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// Warm-light overlay — deterministic, restrained, edge-safe
// ---------------------------------------------------------------------------

export const MinistryWarmLight: React.FC<{ intensity?: number }> = ({
  intensity = 0,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const i = clamp01(intensity);
  if (i <= 0) return null; // explicit off
  // Slow deterministic breathe (~6s cycle), never harsh.
  const breathe = 1 + 0.08 * Math.sin((frame / (fps * 6)) * Math.PI * 2);
  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        opacity: Math.min(1, 0.9 * i * breathe),
        mixBlendMode: "screen",
        background:
          "radial-gradient(ellipse at 22% 18%, rgba(255,196,120,0.55) 0%, " +
          "rgba(255,178,102,0.18) 38%, rgba(0,0,0,0) 70%)",
      }}
    />
  );
};

// ---------------------------------------------------------------------------
// Seeded deterministic particles
// ---------------------------------------------------------------------------

export const mulberry32 = (seed: number): (() => number) => {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

export const MinistryParticles: React.FC<{
  seed?: number;
  intensity?: number;
  reservedBottom?: number; // caption band (px up from the bottom) to avoid
}> = ({ seed = 7, intensity = 0, reservedBottom = 0 }) => {
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const i = clamp01(intensity);
  if (i <= 0) return null; // explicit off

  const count = Math.round(46 * i);
  const rng = mulberry32(seed);
  const parts: { x0: number; y0: number; r: number; speed: number; sway: number; phase: number }[] = [];
  for (let k = 0; k < count; k++) {
    parts.push({
      x0: rng() * width,
      y0: rng() * height,
      r: 1.5 + rng() * 2.8,
      speed: 6 + rng() * 14, // px per second, drifting upward
      sway: 10 + rng() * 24,
      phase: rng() * Math.PI * 2,
    });
  }
  // Particles never enter the reserved caption band (or the last few px).
  const usable = Math.max(1, height - reservedBottom - 10);
  const t = frame / fps;

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {parts.map((p, k) => {
        const y = ((((p.y0 - p.speed * t) % usable) + usable) % usable);
        const x = p.x0 + Math.sin(p.phase + t * 0.6) * p.sway;
        const twinkle = 0.5 + 0.5 * Math.sin(p.phase * 3 + t * 1.7);
        return (
          <div
            key={k}
            style={{
              position: "absolute",
              left: x,
              top: y,
              width: p.r * 2,
              height: p.r * 2,
              borderRadius: "50%",
              background: "rgb(214, 190, 138)",
              opacity: 0.28 * i * (0.4 + 0.6 * twinkle), // subtle — never obscures content
              filter: `blur(${p.r * 0.5}px)`,
            }}
          />
        );
      })}
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// Animated lower third
// ---------------------------------------------------------------------------

export const MinistryLowerThird: React.FC<{
  name: string;
  role?: string;
  position?: string; // "left" | "center"
  accentColor: string;
  textColor: string;
  mutedTextColor: string;
  headingFont: string;
  bodyFont: string;
  // Reserved caption band measured UP from the bottom edge in px
  // (0 = no captions in this render → normal safe-bottom placement).
  reservedBottom?: number;
}> = ({
  name, role, position = "left", accentColor, textColor, mutedTextColor,
  headingFont, bodyFont, reservedBottom = 0,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames, width, height } = useVideoConfig();
  if (!name) return null; // safe no-op when no lower-third data is supplied

  const sx = width / 1920;
  const sy = height / 1080;
  const edge = Math.min(Math.round(0.5 * fps), Math.floor(durationInFrames / 3));
  const enter = interpolate(frame, [0, edge], [0, 1], {
    extrapolateLeft: "clamp", extrapolateRight: "clamp",
  });
  const exit = interpolate(
    frame, [durationInFrames - edge, durationInFrames - 1], [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  // Horizontal-only travel: the box never dips toward the caption region.
  const slide = (1 - enter) * -60 * sx + (1 - exit) * -24 * sx;
  const bottomOffset = Math.max(reservedBottom + 28 * sy, 96 * sy);

  const centered = position === "center";
  return (
    <div
      style={{
        position: "absolute",
        bottom: bottomOffset,
        left: centered ? "50%" : 96 * sx,
        transform: centered
          ? `translateX(calc(-50% + ${slide}px))`
          : `translateX(${slide}px)`,
        opacity: Math.min(enter, exit),
        display: "flex",
        alignItems: "stretch",
        maxWidth: 0.44 * width,
        background: "rgba(10, 14, 22, 0.62)",
        borderRadius: 10 * sx,
        overflow: "hidden",
      }}
    >
      <div style={{ width: 6 * sx, background: accentColor, flexShrink: 0 }} />
      <div style={{ padding: `${16 * sy}px ${26 * sx}px` }}>
        <div
          style={{
            fontFamily: headingFont,
            fontSize: 40 * sx,
            lineHeight: 1.2,
            color: textColor,
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
          }}
        >
          {name}
        </div>
        {role && (
          <div
            style={{
              fontFamily: bodyFont,
              fontSize: 25 * sx,
              color: mutedTextColor,
              marginTop: 5 * sy,
            }}
          >
            {role}
          </div>
        )}
      </div>
    </div>
  );
};
