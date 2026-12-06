"use client";

import { useId } from "react";

export type VisualMood = "default" | "danger";

const COS30 = 0.8660254;
const SIN30 = 0.5;
const OX = 410;
const OY = 385;

function iso(x: number, y: number, z = 0): [number, number] {
  return [
    Math.round((OX + (x - y) * COS30) * 10) / 10,
    Math.round((OY + (x + y) * SIN30 - z) * 10) / 10,
  ];
}

function pts(coords: [number, number, number][]): string {
  return coords.map(([x, y, z]) => iso(x, y, z).join(",")).join(" ");
}

interface IsoBoxProps {
  x: number;
  y: number;
  z: number;
  dx: number;
  dy: number;
  dz: number;
  top: string;
  left: string;
  right: string;
  stroke?: string;
  strokeWidth?: number;
}

function IsoBox({ x, y, z, dx, dy, dz, top, left, right, stroke, strokeWidth = 0.8 }: IsoBoxProps) {
  const topFace = pts([
    [x, y, z + dz],
    [x + dx, y, z + dz],
    [x + dx, y + dy, z + dz],
    [x, y + dy, z + dz],
  ]);
  const leftFace = pts([
    [x, y + dy, z + dz],
    [x + dx, y + dy, z + dz],
    [x + dx, y + dy, z],
    [x, y + dy, z],
  ]);
  const rightFace = pts([
    [x + dx, y, z + dz],
    [x + dx, y + dy, z + dz],
    [x + dx, y + dy, z],
    [x + dx, y, z],
  ]);

  return (
    <g>
      <polygon points={leftFace} fill={left} stroke={stroke} strokeWidth={stroke ? strokeWidth : 0} strokeLinejoin="round" />
      <polygon points={rightFace} fill={right} stroke={stroke} strokeWidth={stroke ? strokeWidth : 0} strokeLinejoin="round" />
      <polygon points={topFace} fill={top} stroke={stroke} strokeWidth={stroke ? strokeWidth : 0} strokeLinejoin="round" />
    </g>
  );
}

/** Stylized isometric IT support specialist wearing a headset and holding a glowing tablet */
function SupportSpecialist({ x, y, z, accentLight }: { x: number; y: number; z: number; accentLight: string }) {
  const [cx, cy] = iso(x, y, z);
  return (
    <g transform={`translate(${cx}, ${cy})`}>
      <ellipse cx="0" cy="2" rx="18" ry="9" fill="#2b070f" opacity="0.28" />
      <ellipse cx="-6" cy="-1" rx="6" ry="3.2" fill="#3a0a14" />
      <ellipse cx="6" cy="2" rx="6" ry="3.2" fill="#3a0a14" />
      {/* Trousers */}
      <path d="M -9 -38 L -10 -2 L -2 -2 L -1 -36 Z" fill="#9e0022" />
      <path d="M 1 -36 L 2 1 L 10 1 L 11 -38 Z" fill="#c8002a" />
      {/* Crisp collared shirt + ID lanyard */}
      <path
        d="M -13 -76 C -13 -84 13 -84 13 -76 L 15 -38 C 8 -34 -8 -34 -14 -38 Z"
        fill="#ebe7dc"
        stroke="#590a1c"
        strokeWidth="0.9"
        strokeOpacity="0.35"
      />
      <path d="M -5 -81 L 0 -72 L 5 -81" fill="none" stroke="#ef0032" strokeWidth="1.5" strokeLinecap="round" />
      <rect x="-2.5" y="-71" width="5" height="7" rx="1" fill={accentLight} />
      {/* Left arm holding tablet */}
      <path d="M -11 -72 L -26 -58 L -18 -51 L -6 -62 Z" fill="#dbd5c7" />
      {/* Right arm */}
      <path d="M 11 -70 L 18 -52 L 10 -49 L 4 -62 Z" fill="#e2ddd0" />
      {/* Glowing tablet with checkmark */}
      <g className="iso-tablet-glow">
        <polygon points="-34,-70 -15,-79 -11,-57 -30,-48" fill="#330812" />
        <polygon points="-32,-68 -17,-75 -14,-59 -29,-52" fill="#ffb3c1" />
        <path
          d="M -26 -62 L -23 -59 L -18 -66"
          fill="none"
          stroke="#590a1c"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
      {/* Head, hair & IT support headset */}
      <rect x="-3.5" y="-88" width="7" height="9" rx="3" fill="#e8b896" />
      <circle cx="0" cy="-96" r="10.5" fill="#f0c4a4" />
      <path
        d="M -10.5 -97 C -11 -108 10 -110 11.5 -97 C 11.5 -92 8 -88 5 -89 C 6 -95 1 -98 -6 -96 C -9 -95 -10.5 -94 -10.5 -97 Z"
        fill="#261418"
      />
      {/* Headset band, earcup & mic boom */}
      <path d="M -10.5 -97 A 11.5 11.5 0 0 1 11 -97" fill="none" stroke="#ef0032" strokeWidth="2.2" strokeLinecap="round" />
      <rect x="-12.5" y="-99" width="4" height="7" rx="2" fill={accentLight} stroke="#3a0a14" strokeWidth="0.9" />
      <path d="M -10.5 -93 Q -8 -89 -2.5 -90" fill="none" stroke="#3a0a14" strokeWidth="1.3" strokeLinecap="round" />
    </g>
  );
}

/** Stylized isometric seated employee typing a help question on a laptop/pad */
function SeatedEmployee({ x, y, z }: { x: number; y: number; z: number }) {
  const [cx, cy] = iso(x, y, z);
  return (
    <g transform={`translate(${cx}, ${cy})`}>
      <ellipse cx="4" cy="4" rx="22" ry="10" fill="#2b070f" opacity="0.24" />
      {/* Seated legs */}
      <path d="M -8 -28 L 12 -18 L 18 4 L 10 6 L 5 -13 L -12 -20 Z" fill="#9e0022" />
      <path d="M -2 -30 L 18 -20 L 24 1 L 17 3 L 11 -15 L -6 -22 Z" fill="#c8002a" />
      <ellipse cx="14" cy="6" rx="5.5" ry="2.8" fill="#3a0a14" />
      <ellipse cx="21" cy="3" rx="5.5" ry="2.8" fill="#3a0a14" />
      {/* Warm ochre sweater */}
      <path
        d="M -15 -62 C -15 -70 7 -70 9 -60 L 10 -28 C 2 -24 -12 -24 -16 -30 Z"
        fill="#e3a64b"
        stroke="#8a5d12"
        strokeWidth="0.8"
        strokeOpacity="0.4"
      />
      <path d="M 3 -56 L 19 -42 L 14 -37 L -1 -48 Z" fill="#ce8b2d" />
      {/* Mini laptop on lap */}
      <polygon points="10,-38 25,-31 19,-26 4,-33" fill="#f5e1e6" />
      <polygon points="25,-31 28,-46 21,-49 18,-34" fill="#3d0914" />
      {/* Head & hair */}
      <circle cx="-3" cy="-76" r="10" fill="#f2c9aa" />
      <path
        d="M -14 -72 C -15 -88 8 -90 9 -75 C 7 -80 -5 -82 -9 -73 C -10 -66 -12 -64 -14 -72 Z"
        fill="#2b171b"
      />
    </g>
  );
}

/** Isometric security shield with checkmark (company account protection) */
function IsoShield({
  x,
  y,
  z,
  accent,
  accentLight,
}: {
  x: number;
  y: number;
  z: number;
  accent: string;
  accentLight: string;
}) {
  const [cx, cy] = iso(x, y, z);
  return (
    <g transform={`translate(${cx}, ${cy})`}>
      <ellipse cx="0" cy="28" rx="18" ry="8.5" fill="#2b070f" opacity="0.28" />
      <g className="iso-float-slow">
        <path
          d="M 4 -30 L 24 -18 L 24 2 C 24 18 10 28 4 32 C -2 28 -16 18 -16 2 L -16 -18 Z"
          fill={accent}
          opacity="0.85"
        />
        <path
          d="M 0 -32 L 20 -20 L 20 0 C 20 16 6 26 0 30 C -6 26 -20 16 -20 0 L -20 -20 Z"
          fill={accentLight}
          stroke="#ffffff"
          strokeWidth="1.5"
        />
        <path
          d="M -7 0 L -1.5 6 L 9 -6"
          fill="none"
          stroke="#ffffff"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
    </g>
  );
}

/** Isometric open laptop with animated Wi-Fi / VPN signal arcs above it */
function IsoLaptopWithWifi({
  x,
  y,
  z,
  accentLight,
  warmTop,
}: {
  x: number;
  y: number;
  z: number;
  accentLight: string;
  warmTop: string;
}) {
  const [wx, wy] = iso(x + 22, y - 4, z + 52);
  return (
    <g>
      <IsoBox x={x} y={y} z={z} dx={44} dy={32} dz={3.5} top="#fbf3f5" left="#f0c7d0" right="#cf8a99" />
      <polygon
        points={pts([
          [x + 6, y + 6, z + 3.6],
          [x + 36, y + 6, z + 3.6],
          [x + 36, y + 24, z + 3.6],
          [x + 6, y + 24, z + 3.6],
        ])}
        fill="#7a1b30"
        opacity="0.35"
      />
      <polygon
        points={pts([
          [x, y, z + 3.5],
          [x + 44, y, z + 3.5],
          [x + 44, y - 6, z + 34],
          [x, y - 6, z + 34],
        ])}
        fill="#470c19"
      />
      <polygon
        points={pts([
          [x + 3, y - 0.5, z + 6.5],
          [x + 41, y - 0.5, z + 6.5],
          [x + 41, y - 5.2, z + 31],
          [x + 3, y - 5.2, z + 31],
        ])}
        fill="#fcebef"
      />
      {/* Chat/help lines on laptop display */}
      <polygon
        points={pts([
          [x + 8, y - 2.4, z + 24],
          [x + 26, y - 2.4, z + 24],
          [x + 26, y - 2.8, z + 26.5],
          [x + 8, y - 2.8, z + 26.5],
        ])}
        fill="#ef0032"
        className="iso-pulse-line"
      />
      <polygon
        points={pts([
          [x + 8, y - 1.8, z + 18],
          [x + 34, y - 1.8, z + 18],
          [x + 34, y - 2.2, z + 20.2],
          [x + 8, y - 2.2, z + 20.2],
        ])}
        fill={warmTop}
        className="iso-pulse-line-delay"
      />
      <polygon
        points={pts([
          [x + 8, y - 1.2, z + 12],
          [x + 28, y - 1.2, z + 12],
          [x + 28, y - 1.6, z + 14.2],
          [x + 8, y - 1.6, z + 14.2],
        ])}
        fill="#ff4d6d"
      />

      {/* Animated Wi-Fi / VPN connection arcs floating gently above the laptop */}
      <g transform={`translate(${wx}, ${wy})`}>
        <circle cx="0" cy="6" r="2.2" fill={accentLight} />
        <path
          d="M -6 1 A 8.5 8.5 0 0 1 6 1"
          fill="none"
          stroke={accentLight}
          strokeWidth="1.8"
          strokeLinecap="round"
          className="iso-wifi-1"
        />
        <path
          d="M -11 -4 A 15 15 0 0 1 11 -4"
          fill="none"
          stroke={accentLight}
          strokeWidth="1.8"
          strokeLinecap="round"
          className="iso-wifi-2"
        />
        <path
          d="M -16 -9 A 22 22 0 0 1 16 -9"
          fill="none"
          stroke={warmTop}
          strokeWidth="1.8"
          strokeLinecap="round"
          className="iso-wifi-3"
        />
      </g>
    </g>
  );
}

/** Isometric stack of tracked request slips with a crisp resolved checkmark badge */
function IsoRequestSlips({
  x,
  y,
  z,
  accent,
  accentLight,
}: {
  x: number;
  y: number;
  z: number;
  accent: string;
  accentLight: string;
}) {
  const [bx, by] = iso(x + 42, y + 14, z + 15.5);
  return (
    <g>
      <IsoBox x={x} y={y} z={z} dx={56} dy={46} dz={8} top="#fdf2f4" left="#f0c7d0" right="#cf8a99" />
      <IsoBox x={x + 2} y={y + 2} z={z + 8} dx={52} dy={42} dz={6} top="#ffffff" left="#f6d8df" right="#dc9fad" />
      {[0, 1, 2].map((row) => (
        <line
          key={row}
          x1={iso(x + 11, y + 16 + row * 8, z + 14.3)[0]}
          y1={iso(x + 11, y + 16 + row * 8, z + 14.3)[1]}
          x2={iso(x + (row === 2 ? 30 : 38), y + 16 + row * 8, z + 14.3)[0]}
          y2={iso(x + (row === 2 ? 30 : 38), y + 16 + row * 8, z + 14.3)[1]}
          stroke="#9e2a43"
          strokeWidth="1.6"
          strokeLinecap="round"
          opacity={row === 0 ? 0.65 : 0.35}
        />
      ))}
      {/* Crisp checkmark seal on the top slip */}
      <g transform={`translate(${bx}, ${by})`}>
        <ellipse cx="0" cy="0" rx="8.5" ry="5.5" fill={accentLight} stroke={accent} strokeWidth="0.9" />
        <path
          d="M -3.2 0 L -0.8 2 L 3.4 -2"
          fill="none"
          stroke="#ffffff"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
    </g>
  );
}

/** Isometric Open Help Guide Book (representing IT's approved help pages) */
function IsoGuideBook({
  x,
  y,
  z,
  accent,
  warmTop,
  warmBottom,
}: {
  x: number;
  y: number;
  z: number;
  accent: string;
  warmTop: string;
  warmBottom: string;
}) {
  const [tx, ty] = iso(x + 22, y + 14, z + 34);
  return (
    <g>
      {/* Book hard cover base */}
      <IsoBox x={x} y={y} z={z} dx={48} dy={40} dz={4} top={accent} left="#5e091b" right="#3d0511" />
      {/* Left open page stack */}
      <IsoBox x={x + 3} y={y + 3} z={z + 4} dx={20} dy={34} dz={7} top="#ffffff" left="#f3d4dc" right="#d69ba8" />
      {/* Right open page stack */}
      <IsoBox x={x + 25} y={y + 3} z={z + 4} dx={20} dy={34} dz={7} top="#fff8fa" left="#f3d4dc" right="#cc8d9c" />
      {/* Spine crease */}
      <line
        x1={iso(x + 24, y + 3, z + 11.2)[0]}
        y1={iso(x + 24, y + 3, z + 11.2)[1]}
        x2={iso(x + 24, y + 37, z + 11.2)[0]}
        y2={iso(x + 24, y + 37, z + 11.2)[1]}
        stroke="#a33c53"
        strokeWidth="1.4"
      />
      {/* Left page text lines */}
      {[0, 1, 2].map((r) => (
        <line
          key={`lp-${r}`}
          x1={iso(x + 7, y + 10 + r * 8, z + 11.3)[0]}
          y1={iso(x + 7, y + 10 + r * 8, z + 11.3)[1]}
          x2={iso(x + 19, y + 10 + r * 8, z + 11.3)[0]}
          y2={iso(x + 19, y + 10 + r * 8, z + 11.3)[1]}
          stroke="#9e2a43"
          strokeWidth="1.4"
          strokeLinecap="round"
          opacity="0.45"
        />
      ))}
      {/* Right page text lines */}
      {[0, 1, 2].map((r) => (
        <line
          key={`rp-${r}`}
          x1={iso(x + 29, y + 10 + r * 8, z + 11.3)[0]}
          y1={iso(x + 29, y + 10 + r * 8, z + 11.3)[1]}
          x2={iso(x + (r === 2 ? 38 : 41), y + 10 + r * 8, z + 11.3)[0]}
          y2={iso(x + (r === 2 ? 38 : 41), y + 10 + r * 8, z + 11.3)[1]}
          stroke="#9e2a43"
          strokeWidth="1.4"
          strokeLinecap="round"
          opacity="0.45"
        />
      ))}
      {/* Floating warm bookmark / verified guide badge bobbing gently above the open book */}
      <g transform={`translate(${tx}, ${ty})`}>
        <g className="iso-float-gentle">
          <path
            d="M -7 -12 H 7 V 6 L 0 1 L -7 6 Z"
            fill={warmTop}
            stroke={warmBottom}
            strokeWidth="1"
            strokeLinejoin="round"
          />
          <circle cx="0" cy="-5" r="2.2" fill="#ffffff" />
        </g>
      </g>
    </g>
  );
}

/** Floating employee speech bubble with animated typing dots (• • •) */
function IsoTypingBubble({
  x,
  y,
  z,
  accentLight,
  warmTop,
}: {
  x: number;
  y: number;
  z: number;
  accentLight: string;
  warmTop: string;
}) {
  const [cx, cy] = iso(x, y, z);
  return (
    <g transform={`translate(${cx}, ${cy})`}>
      <g className="iso-float-medium">
        {/* Frosted speech bubble */}
        <path
          d="M -26 -16 H 26 A 8 8 0 0 1 34 -8 V 8 A 8 8 0 0 1 26 16 H 4 L -6 25 L -6 16 H -26 A 8 8 0 0 1 -34 8 V -8 A 8 8 0 0 1 -26 -16 Z"
          fill="#5c091c"
          fillOpacity="0.88"
          stroke={accentLight}
          strokeWidth="1.3"
        />
        {/* Animated 3 typing dots */}
        <circle cx="-12" cy="0" r="3.4" fill={accentLight} className="iso-dot-1" />
        <circle cx="0" cy="0" r="3.4" fill="#ffffff" className="iso-dot-2" />
        <circle cx="12" cy="0" r="3.4" fill={warmTop} className="iso-dot-3" />
      </g>
    </g>
  );
}

export function BrandMark({ title = "IT Help" }: { title?: string }) {
  return (
    <span className="login-brand">
      <span aria-hidden="true" className="login-brand-square">
        S
      </span>
      <span className="login-brand-name">{title}</span>
    </span>
  );
}

export function WarningTriangleIcon({ className }: { className?: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" className={className} aria-hidden="true">
      <path
        d="M8 2.25L14.25 13.25H1.75L8 2.25Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <line x1="8" y1="6.25" x2="8" y2="9.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="8" cy="11.35" r="0.75" fill="currentColor" />
    </svg>
  );
}

export default function LoginVisual({ mood = "default" }: { mood?: VisualMood }) {
  const uid = useId();
  const isDanger = mood === "danger";

  const screenGlowId = `${uid}-screen-glow`;
  const beamGradId = `${uid}-beam`;
  const cardWarmId = `${uid}-card-warm`;
  const cardDarkId = `${uid}-card-dark`;

  const accentPrimary = isDanger ? "#b83b2e" : "#ef0032";
  const accentLight = isDanger ? "#f08b80" : "#ff6b86";
  const warmTop = isDanger ? "#f39c92" : "#f0b95b";
  const warmBottom = isDanger ? "#b83b2e" : "#c77d1e";

  const track1D = `M ${iso(-92, 16, 16).join(" ")} L ${iso(-12, 16, 16).join(" ")} L ${iso(-12, 108, 16).join(" ")}`;
  const track2D = `M ${iso(62, 118, 16).join(" ")} L ${iso(62, 46, 16).join(" ")} L ${iso(132, 46, 16).join(" ")}`;

  const [sparkX, sparkY] = iso(18.8, -28, 134);
  const [envX, envY] = iso(-51.5, -107, 138);
  const [keyX, keyY] = iso(67, -131.5, 148);
  const [checkChatX, checkChatY] = iso(-9.2, -31, 83);

  return (
    <aside className={`login-visual-panel${isDanger ? " login-visual-panel--danger" : ""}`} aria-hidden="true">
      <svg viewBox="80 80 660 560" fill="none" className="login-iso-svg">
        <defs>
          <linearGradient id={screenGlowId} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#fff5f7" />
            <stop offset="55%" stopColor="#ffd1db" />
            <stop offset="100%" stopColor="#ff8fa3" />
          </linearGradient>
          <linearGradient id={beamGradId} x1="0" y1="1" x2="0" y2="0">
            <stop offset="0%" stopColor={accentLight} stopOpacity="0.28" />
            <stop offset="100%" stopColor={accentLight} stopOpacity="0" />
          </linearGradient>
          <linearGradient id={cardWarmId} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={warmTop} />
            <stop offset="100%" stopColor={warmBottom} />
          </linearGradient>
          <linearGradient id={cardDarkId} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#6e0920" />
            <stop offset="100%" stopColor="#3d0512" />
          </linearGradient>
        </defs>

        {/* Ambient floating shadow under platform */}
        <polygon
          points={pts([
            [-172, -162, -24],
            [172, -162, -24],
            [172, 172, -24],
            [-172, 172, -24],
          ])}
          fill="#24040b"
          opacity="0.34"
        />

        {/* Main Isometric Platform Slab */}
        <IsoBox
          x={-166}
          y={-156}
          z={0}
          dx={334}
          dy={328}
          dz={15}
          top={isDanger ? "#291a19" : "#540a1a"}
          left={isDanger ? "#1b100f" : "#3a0611"}
          right={isDanger ? "#130b0a" : "#29040c"}
          stroke={isDanger ? "#733731" : "#b81d3f"}
          strokeWidth={1.1}
        />

        {/* Recessed architectural floor grid */}
        {[-110, -55, 0, 55, 110].map((v) => (
          <g key={`grid-${v}`} opacity="0.22">
            <line
              x1={iso(v, -150, 15.2)[0]}
              y1={iso(v, -150, 15.2)[1]}
              x2={iso(v, 166, 15.2)[0]}
              y2={iso(v, 166, 15.2)[1]}
              stroke={accentLight}
              strokeWidth="1"
            />
            <line
              x1={iso(-160, v, 15.2)[0]}
              y1={iso(-160, v, 15.2)[1]}
              x2={iso(162, v, 15.2)[0]}
              y2={iso(162, v, 15.2)[1]}
              stroke={accentLight}
              strokeWidth="1"
            />
          </g>
        ))}

        {/* Luminous animated floor connection tracks */}
        <path d={track1D} stroke={accentLight} strokeWidth="2" strokeDasharray="6 6" opacity="0.65" className="iso-track-flow" />
        <path d={track2D} stroke={warmTop} strokeWidth="2" strokeDasharray="6 6" opacity="0.65" className="iso-track-flow-reverse" />

        {/* Glowing traveling pulses along tracks */}
        <circle r="3.5" fill="#ffffff" className="iso-motion-dot">
          <animateMotion dur="3.6s" repeatCount="indefinite" path={track1D} />
        </circle>
        <circle r="3.5" fill={warmTop} className="iso-motion-dot">
          <animateMotion dur="4.2s" repeatCount="indefinite" path={track2D} />
        </circle>

        {/* Left Pedestal + Seated Employee asking IT */}
        <IsoBox x={-148} y={-24} z={15} dx={74} dy={72} dz={22} top="#fcf2f4" left="#f0c7d0" right="#cf8a99" />
        <SeatedEmployee x={-114} y={10} z={37} />

        {/* Floating Speech Bubble with animated typing dots above/beside seated employee */}
        <IsoTypingBubble x={-140} y={14} z={134} accentLight={accentLight} warmTop={warmTop} />

        {/* Center Hero Pedestal */}
        <IsoBox x={-50} y={-72} z={15} dx={112} dy={112} dz={32} top="#fff5f7" left="#f0c7d0" right="#cc7e90" />
        <polygon
          points={pts([
            [-34, -56, 47.5],
            [46, -56, 47.5],
            [46, 24, 47.5],
            [-34, 24, 47.5],
          ])}
          fill="none"
          stroke={accentLight}
          strokeWidth="1.5"
          opacity="0.7"
        />

        {/* Soft upward light beam rising from top of central help portal */}
        <polygon
          points={pts([
            [-24, -54, 184],
            [-24, 26, 184],
            [-24, 26, 262],
            [-24, -54, 262],
          ])}
          fill={`url(#${beamGradId})`}
        />

        {/* Central Tall Isometric IT Help Chat Display */}
        <g>
          <IsoBox x={-24} y={-54} z={47} dx={14} dy={80} dz={138} top="#590a1c" left="#380611" right="#4a0817" />
          <polygon
            points={pts([
              [-9.6, -48, 55],
              [-9.6, 20, 55],
              [-9.6, 20, 177],
              [-9.6, -48, 177],
            ])}
            fill={`url(#${screenGlowId})`}
          />
          {/* Top bezel notch */}
          <polygon
            points={pts([
              [-9.4, -24, 172],
              [-9.4, -4, 172],
              [-9.4, -4, 176],
              [-9.4, -24, 176],
            ])}
            fill="#4a0817"
          />
          {/* Chat bubble 1 (employee question — top right of screen) */}
          <polygon
            points={pts([
              [-9.3, -24, 146],
              [-9.3, 14, 146],
              [-9.3, 14, 162],
              [-9.3, -24, 162],
            ])}
            fill="#ffffff"
            opacity="0.92"
          />
          <line
            x1={iso(-9.1, -18, 154)[0]}
            y1={iso(-9.1, -18, 154)[1]}
            x2={iso(-9.1, 8, 154)[0]}
            y2={iso(-9.1, 8, 154)[1]}
            stroke="#7a1b30"
            strokeWidth="2.2"
            strokeLinecap="round"
            opacity="0.55"
          />
          {/* Chat bubble 2 (resolved confirmation — lower left of screen) */}
          <polygon
            points={pts([
              [-9.3, -42, 70],
              [-9.3, 4, 70],
              [-9.3, 4, 96],
              [-9.3, -42, 96],
            ])}
            fill={accentPrimary}
            opacity="0.88"
          />
          <g transform={`translate(${checkChatX}, ${checkChatY})`}>
            <circle cx="0" cy="0" r="6" fill={accentLight} />
            <path d="M -2.5 0 L -0.5 2 L 3 -2" fill="none" stroke="#ffffff" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </g>
          <line
            x1={iso(-9.1, -18, 86)[0]}
            y1={iso(-9.1, -18, 86)[1]}
            x2={iso(-9.1, -2, 86)[0]}
            y2={iso(-9.1, -2, 86)[1]}
            stroke="#ffffff"
            strokeWidth="2"
            strokeLinecap="round"
            opacity="0.9"
          />
          <line
            x1={iso(-9.1, -18, 78)[0]}
            y1={iso(-9.1, -18, 78)[1]}
            x2={iso(-9.1, -8, 78)[0]}
            y2={iso(-9.1, -8, 78)[1]}
            stroke="#ffffff"
            strokeWidth="1.8"
            strokeLinecap="round"
            opacity="0.6"
          />
        </g>

        {/* Floating Warm Ochre Help Answer Card hovering in front of Hero Screen */}
        <g className="iso-float-hero">
          <polygon
            points={pts([
              [18, -46, 94],
              [18, 30, 94],
              [18, 30, 154],
              [18, -46, 154],
            ])}
            fill={`url(#${cardWarmId})`}
            stroke="#ffffff"
            strokeWidth="1.3"
            strokeOpacity="0.5"
          />
          {/* Geometric sparkle icon on the floating answer card */}
          <g transform={`translate(${sparkX}, ${sparkY})`}>
            <path
              d="M 0 -9 L 2.4 -2.4 L 9 0 L 2.4 2.4 L 0 9 L -2.4 2.4 L -9 0 L -2.4 -2.4 Z"
              fill="#ffffff"
              className="iso-sparkle"
            />
          </g>
          {/* Clean animated reply lines inside floating answer card */}
          <line
            x1={iso(18.6, -12, 138)[0]}
            y1={iso(18.6, -12, 138)[1]}
            x2={iso(18.6, 20, 138)[0]}
            y2={iso(18.6, 20, 138)[1]}
            stroke="#ffffff"
            strokeWidth="3"
            strokeLinecap="round"
            className="iso-pulse-line"
          />
          <line
            x1={iso(18.6, -34, 120)[0]}
            y1={iso(18.6, -34, 120)[1]}
            x2={iso(18.6, 20, 120)[0]}
            y2={iso(18.6, 20, 120)[1]}
            stroke="#ffffff"
            strokeWidth="2.4"
            strokeLinecap="round"
            opacity="0.82"
            className="iso-pulse-line-delay"
          />
          <line
            x1={iso(18.6, -34, 108)[0]}
            y1={iso(18.6, -34, 108)[1]}
            x2={iso(18.6, 8, 108)[0]}
            y2={iso(18.6, 8, 108)[1]}
            stroke="#ffffff"
            strokeWidth="2.4"
            strokeLinecap="round"
            opacity="0.65"
          />
        </g>

        {/* Floating Email / Message Card (upper left of hero screen) */}
        <g className="iso-float-slow">
          <polygon
            points={pts([
              [-52, -134, 118],
              [-52, -80, 118],
              [-52, -80, 158],
              [-52, -134, 158],
            ])}
            fill={`url(#${cardDarkId})`}
            stroke={accentLight}
            strokeWidth="1.2"
          />
          {/* Minimalist envelope glyph */}
          <g transform={`translate(${envX}, ${envY})`}>
            <rect x="-10" y="-7" width="20" height="14" rx="2" fill="none" stroke={accentLight} strokeWidth="1.6" />
            <path d="M -9 -6 L 0 1 L 9 -6" fill="none" stroke={accentLight} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </g>
        </g>

        {/* Floating Access / Key Card (upper right) */}
        <g className="iso-float-medium">
          <polygon
            points={pts([
              [42, -132, 128],
              [92, -132, 128],
              [92, -132, 168],
              [42, -132, 168],
            ])}
            fill={`url(#${cardDarkId})`}
            stroke={warmTop}
            strokeWidth="1.2"
          />
          {/* Minimalist key / access glyph */}
          <g transform={`translate(${keyX}, ${keyY})`}>
            <circle cx="-6" cy="0" r="5" fill="none" stroke={warmTop} strokeWidth="1.7" />
            <path d="M -1 0 H 11 M 7 0 V 4 M 11 0 V 3" fill="none" stroke={warmTop} strokeWidth="1.7" strokeLinecap="round" />
          </g>
        </g>

        {/* Floating Quick-Help Card (mid-right) */}
        <g className="iso-float-slow">
          <polygon
            points={pts([
              [82, -98, 82],
              [126, -98, 82],
              [126, -98, 116],
              [82, -98, 116],
            ])}
            fill={`url(#${cardWarmId})`}
            opacity="0.92"
          />
          <line
            x1={iso(92, -97.5, 104)[0]}
            y1={iso(92, -97.5, 104)[1]}
            x2={iso(116, -97.5, 104)[0]}
            y2={iso(116, -97.5, 104)[1]}
            stroke="#ffffff"
            strokeWidth="2.2"
            strokeLinecap="round"
          />
          <line
            x1={iso(92, -97.5, 94)[0]}
            y1={iso(92, -97.5, 94)[1]}
            x2={iso(110, -97.5, 94)[0]}
            y2={iso(110, -97.5, 94)[1]}
            stroke="#ffffff"
            strokeWidth="2"
            strokeLinecap="round"
            opacity="0.72"
          />
        </g>

        {/* Front-left Pedestal + Floating Security Shield */}
        <IsoBox x={-122} y={76} z={15} dx={60} dy={60} dz={24} top="#fff5f7" left="#f0c7d0" right="#cc7e90" />
        <IsoShield x={-92} y={106} z={68} accent={accentPrimary} accentLight={accentLight} />

        {/* Front-center Tracked Request Slips with Checkmark Seal */}
        <IsoRequestSlips x={-32} y={104} z={15} accent={accentPrimary} accentLight={accentLight} />

        {/* Front-right Pedestal + IT Support Specialist with Headset */}
        <IsoBox x={58} y={58} z={15} dx={60} dy={60} dz={38} top="#fff5f7" left="#f0c7d0" right="#cc7e90" />
        <SupportSpecialist x={88} y={88} z={53} accentLight={accentLight} />

        {/* Mid-right Pedestal + Open IT Help Guide Book */}
        <IsoBox x={100} y={-28} z={15} dx={56} dy={56} dz={22} top="#fff5f7" left="#f0c7d0" right="#cc7e90" />
        <IsoGuideBook x={104} y={-20} z={37} accent={accentPrimary} warmTop={warmTop} warmBottom={warmBottom} />

        {/* Far-right Pedestal + Open Laptop with Animated Wi-Fi / VPN Signal */}
        <IsoBox x={96} y={-114} z={15} dx={60} dy={54} dz={20} top="#fff5f7" left="#f0c7d0" right="#cc7e90" />
        <IsoLaptopWithWifi x={104} y={-102} z={35} accentLight={accentLight} warmTop={warmTop} />

        {/* Ambient Floating Geometric Motes */}
        {[
          { x: -75, y: -120, z: 162, size: 7, color: accentLight, cls: "iso-mote-a" },
          { x: -12, y: -102, z: 196, size: 5, color: "#ffffff", cls: "iso-mote-b" },
          { x: 64, y: -68, z: 178, size: 6, color: warmTop, cls: "iso-mote-a" },
          { x: 118, y: -42, z: 128, size: 5, color: accentLight, cls: "iso-mote-b" },
          { x: -130, y: 126, z: 86, size: 6, color: "#ffffff", cls: "iso-mote-a" },
          { x: 26, y: 146, z: 54, size: 5, color: warmTop, cls: "iso-mote-b" },
        ].map((m, i) => {
          const [mx, my] = iso(m.x, m.y, m.z);
          return (
            <g key={`mote-${i}`} transform={`translate(${mx}, ${my})`}>
              <g className={m.cls}>
                <rect
                  x={-m.size / 2}
                  y={-m.size / 2}
                  width={m.size}
                  height={m.size}
                  rx="1.5"
                  transform="rotate(45)"
                  fill={m.color}
                  opacity="0.78"
                />
              </g>
            </g>
          );
        })}
      </svg>
    </aside>
  );
}
