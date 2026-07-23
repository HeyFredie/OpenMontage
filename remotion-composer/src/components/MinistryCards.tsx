// Ministry card scenes for the cinematic_ministry visual preset (Phase 3A).
//
// All cards render inside their cut's fixed Sequence window — the envelope
// animates opacity (fade_through_background) or opacity + a small rise
// (soft_rise) WITHIN the window, so cut boundaries, narration timing,
// caption timing, and total duration are never altered.
//
// Fonts are CSS font stacks resolved from locally installed fonts; this
// module performs no font fetching.

import React from "react";
import {
  AbsoluteFill,
  Img,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export interface MinistryConfig {
  preset?: string;
  name?: string;
  logo?: string;
  logoPlacement?: string;
  transitionStyle?: string;
  transitionDuration?: number;
  titlePrimary?: string;
  titleSecondary?: string;
  closingPrimary?: string;
  closingSecondary?: string;
}

interface CardTheme {
  accentColor: string;
  textColor: string;
  mutedTextColor: string;
  headingFont: string;
  bodyFont: string;
}

const SAFE_X = 120; // horizontal safe margin at 1920
const SAFE_Y = 96; // vertical safe margin at 1080

const placementIncludes = (placement: string | undefined, spot: string): boolean => {
  const p = placement || "all";
  if (p === "none") return false;
  if (p === "all") return true;
  if (p === "intro_closing") return spot === "intro" || spot === "closing";
  return p === spot;
};

// ---------------------------------------------------------------------------
// Scene envelope — restrained entrance/exit inside the fixed scene window
// ---------------------------------------------------------------------------

export const MinistrySceneEnvelope: React.FC<{
  transitionStyle?: string;
  transitionDuration?: number;
  children: React.ReactNode;
}> = ({ transitionStyle, transitionDuration, children }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const requested = Math.round((transitionDuration ?? 0.6) * fps);
  const t = Math.max(1, Math.min(requested, Math.floor(durationInFrames / 2)));
  const enter = interpolate(frame, [0, t], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const exit = interpolate(
    frame,
    [durationInFrames - t, durationInFrames - 1],
    [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  const opacity = Math.min(enter, exit);
  const rise =
    transitionStyle === "soft_rise" ? (1 - enter) * 34 - (1 - exit) * 14 : 0;
  return (
    <AbsoluteFill style={{ opacity, transform: `translateY(${rise}px)` }}>
      {children}
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// Shared card scaffolding
// ---------------------------------------------------------------------------

const CardShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { width, height } = useVideoConfig();
  const sx = width / 1920;
  const sy = height / 1080;
  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        padding: `${SAFE_Y * sy}px ${SAFE_X * sx}px`,
        textAlign: "center",
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

const MinistryEyebrow: React.FC<{ text: string; theme: CardTheme }> = ({
  text,
  theme,
}) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <div
      style={{
        fontFamily: theme.bodyFont,
        fontSize: 26 * s,
        letterSpacing: `${7 * s}px`,
        textTransform: "uppercase",
        color: theme.accentColor,
        marginBottom: 34 * s,
      }}
    >
      {text}
    </div>
  );
};

const GoldRule: React.FC<{ theme: CardTheme }> = ({ theme }) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <div
      style={{
        width: 150 * s,
        height: Math.max(2, 3 * s),
        background: theme.accentColor,
        margin: `${30 * s}px auto`,
        opacity: 0.9,
      }}
    />
  );
};

const CardLogo: React.FC<{ src: string }> = ({ src }) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <Img
      src={src}
      style={{
        height: 110 * s,
        width: "auto", // aspect ratio preserved
        marginBottom: 30 * s,
        objectFit: "contain",
      }}
    />
  );
};

// ---------------------------------------------------------------------------
// Cards
// ---------------------------------------------------------------------------

export const MinistryTitleCard: React.FC<{
  primary: string;
  secondary?: string;
  ministry: MinistryConfig;
  theme: CardTheme;
}> = ({ primary, secondary, ministry, theme }) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <CardShell>
      {ministry.logo && placementIncludes(ministry.logoPlacement, "intro") && (
        <CardLogo src={ministry.logo} />
      )}
      {ministry.name && <MinistryEyebrow text={ministry.name} theme={theme} />}
      <div
        style={{
          fontFamily: theme.headingFont,
          fontSize: 108 * s,
          lineHeight: 1.12,
          color: theme.textColor,
          maxWidth: 1440 * s,
        }}
      >
        {primary}
      </div>
      <GoldRule theme={theme} />
      {secondary && (
        <div
          style={{
            fontFamily: theme.bodyFont,
            fontSize: 34 * s,
            color: theme.mutedTextColor,
            maxWidth: 1200 * s,
            lineHeight: 1.5,
          }}
        >
          {secondary}
        </div>
      )}
    </CardShell>
  );
};

export const MinistrySectionCard: React.FC<{
  primary: string;
  secondary?: string;
  theme: CardTheme;
}> = ({ primary, secondary, theme }) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <CardShell>
      <GoldRule theme={theme} />
      <div
        style={{
          fontFamily: theme.headingFont,
          fontSize: 76 * s,
          lineHeight: 1.18,
          color: theme.textColor,
          maxWidth: 1440 * s,
        }}
      >
        {primary}
      </div>
      {secondary && (
        <div
          style={{
            fontFamily: theme.bodyFont,
            fontSize: 30 * s,
            color: theme.mutedTextColor,
            marginTop: 24 * s,
            maxWidth: 1200 * s,
            lineHeight: 1.5,
          }}
        >
          {secondary}
        </div>
      )}
    </CardShell>
  );
};

export const MinistryScriptureCard: React.FC<{
  verse: string;
  reference?: string;
  theme: CardTheme;
}> = ({ verse, reference, theme }) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <CardShell>
      <div
        style={{
          fontFamily: theme.headingFont,
          fontStyle: "italic",
          fontSize: 58 * s,
          lineHeight: 1.45,
          color: theme.textColor,
          maxWidth: 1360 * s,
          overflowWrap: "break-word",
        }}
      >
        {verse}
      </div>
      {reference && (
        <div
          style={{
            fontFamily: theme.bodyFont,
            fontSize: 30 * s,
            letterSpacing: `${5 * s}px`,
            textTransform: "uppercase",
            color: theme.accentColor,
            marginTop: 42 * s,
          }}
        >
          {reference}
        </div>
      )}
    </CardShell>
  );
};

export const MinistryClosingCard: React.FC<{
  primary: string;
  secondary?: string;
  ministry: MinistryConfig;
  theme: CardTheme;
}> = ({ primary, secondary, ministry, theme }) => {
  const { width } = useVideoConfig();
  const s = width / 1920;
  return (
    <CardShell>
      {ministry.logo && placementIncludes(ministry.logoPlacement, "closing") && (
        <CardLogo src={ministry.logo} />
      )}
      <div
        style={{
          fontFamily: theme.headingFont,
          fontSize: 88 * s,
          lineHeight: 1.15,
          color: theme.textColor,
          maxWidth: 1440 * s,
        }}
      >
        {primary}
      </div>
      <GoldRule theme={theme} />
      {secondary && (
        <div
          style={{
            fontFamily: theme.bodyFont,
            fontSize: 32 * s,
            color: theme.mutedTextColor,
            maxWidth: 1200 * s,
            lineHeight: 1.5,
          }}
        >
          {secondary}
        </div>
      )}
      {ministry.name && (
        <div
          style={{
            fontFamily: theme.bodyFont,
            fontSize: 24 * s,
            letterSpacing: `${6 * s}px`,
            textTransform: "uppercase",
            color: theme.accentColor,
            marginTop: 40 * s,
          }}
        >
          {ministry.name}
        </div>
      )}
    </CardShell>
  );
};

// ---------------------------------------------------------------------------
// Persistent corner mark — optional, restrained, never required
// ---------------------------------------------------------------------------

export const MinistryCornerMark: React.FC<{ logo: string }> = ({ logo }) => {
  const { width, height } = useVideoConfig();
  const sx = width / 1920;
  const sy = height / 1080;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <Img
        src={logo}
        style={{
          position: "absolute",
          top: 48 * sy, // inside the safe margin
          right: 48 * sx,
          height: 72 * sy,
          width: "auto", // aspect ratio preserved
          objectFit: "contain",
          opacity: 0.55, // restrained default
        }}
      />
    </AbsoluteFill>
  );
};
