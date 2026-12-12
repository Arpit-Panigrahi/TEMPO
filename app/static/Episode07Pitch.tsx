/**
 * SEGREGATED LEGACY ILLUSTRATIVE ASSET — NOT SERVED BY TEMPO STUDIO.
 * Superseded by live `/api/episode/{id}` payloads and `matches.js` / `structure.html` / `warroom.html`.
 * Kept offline for reference only; fastAPI blocks `/static/Episode07Pitch.tsx` and `/static/data/episode_07_*.json`.
 */
import React, { useEffect, useRef, useState, useMemo } from "react";
import { addPropertyControls, ControlType } from "framer";

/**
 * TEMPO Episode 07 Tactical Pitch Component (Framer Code Component)
 * 
 * Renders an HTML canvas of the attacking third (x: 70-105m, y: 10-60m)
 * from a Metrica tracking frames array.
 * 
 * Readout values (corridor width, offside state, xG) come strictly
 * from fields in the JSON ("modelled"), never computed client-side.
 */

export interface TrackingPlayer {
  id: string;
  team: "att" | "def";
  x: number;
  y: number;
}

export interface TrackingFrame {
  t: number;
  relTimeSec?: number;
  frameIdx?: number;
  players: TrackingPlayer[];
  ball: { x: number; y: number };
  corridorWidth?: number;
  offsideState?: string;
  xG?: number;
}

export interface Episode07PitchProps {
  frames?: string | TrackingFrame[];
  cfFrames?: string | TrackingFrame[];
  step?: number; // Enum: 0, 1, 2, 3
  counterfactual?: boolean;
  showReadout?: boolean;
  width?: number | string;
  height?: number | string;
}

// Cropped Attacking Third Pitch Geometry
const PITCH_CROP = {
  xMin: 70.0,
  xMax: 105.0,
  yMin: 10.0,
  yMax: 60.0,
};

// Design System Tokens
const TOKENS = {
  bg: "#0B0F14",
  surface: "#121820",
  border: "#1E2633",
  text: "#E6EDF3",
  muted: "#8B949E",
  smallText: "#9AA4B2",
  held: "#2EA043",
  rupture: "#F85149",
  fontMono: "'JetBrains Mono', monospace",
};

export default function Episode07Pitch({
  frames = "/static/data/episode_07_frames.json",
  cfFrames = "/static/data/episode_07_cf_frames.json",
  step = 1,
  counterfactual = false,
  showReadout = true,
  width = "100%",
  height = 380,
}: Episode07PitchProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const [loadedActualFrames, setLoadedActualFrames] = useState<TrackingFrame[]>([]);
  const [loadedCfFrames, setLoadedCfFrames] = useState<TrackingFrame[]>([]);
  const [currentStep, setCurrentStep] = useState<number>(step);

  // Sync internal step with prop changes
  useEffect(() => {
    setCurrentStep(step);
  }, [step]);

  // Load actual frames JSON if a URL string was passed
  useEffect(() => {
    if (Array.isArray(frames)) {
      setLoadedActualFrames(frames);
    } else if (typeof frames === "string" && frames.length > 0) {
      fetch(frames)
        .then((res) => res.json())
        .then((data) => {
          if (Array.isArray(data)) setLoadedActualFrames(data);
        })
        .catch((err) => console.warn("Episode07Pitch: Error loading frames JSON", err));
    }
  }, [frames]);

  // Load counterfactual frames JSON if a URL string was passed
  useEffect(() => {
    if (Array.isArray(cfFrames)) {
      setLoadedCfFrames(cfFrames);
    } else if (typeof cfFrames === "string" && cfFrames.length > 0) {
      fetch(cfFrames)
        .then((res) => res.json())
        .then((data) => {
          if (Array.isArray(data)) setLoadedCfFrames(data);
        })
        .catch((err) => console.warn("Episode07Pitch: Error loading cfFrames JSON", err));
    }
  }, [cfFrames]);

  // Active dataset: if counterfactual prop is true or step is 3, prefer cfFrames
  const isCfActive = counterfactual || currentStep === 3;
  const activeDataset = useMemo(() => {
    if (isCfActive && loadedCfFrames.length > 0) {
      return loadedCfFrames;
    }
    return loadedActualFrames;
  }, [isCfActive, loadedCfFrames, loadedActualFrames]);

  // Map step enum 0-3 to frame index within the ~108 frame window:
  // Step 0: Baseline (frame 0)
  // Step 1: Step-Out Rupture (frame 25)
  // Step 2: Corridor Dilated (frame 80)
  // Step 3: Counterfactual Intervention (frame 0 of cf dataset, or frame 107)
  const activeFrameIndex = useMemo(() => {
    if (activeDataset.length === 0) return 0;
    const len = activeDataset.length;
    switch (currentStep) {
      case 0:
        return 0;
      case 1:
        return Math.min(25, len - 1);
      case 2:
        return Math.min(80, len - 1);
      case 3:
        return len - 1;
      default:
        return 0;
    }
  }, [currentStep, activeDataset]);

  const activeFrame = activeDataset[activeFrameIndex];

  // Render Canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let animId: number | null = null;
    const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const render = () => {
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      const displayW = Math.floor(rect.width);
      const displayH = Math.floor(rect.height);

      if (canvas.width !== displayW * dpr || canvas.height !== displayH * dpr) {
        canvas.width = displayW * dpr;
        canvas.height = displayH * dpr;
      }

      const margin = 14 * dpr;
      const drawW = canvas.width - margin * 2;
      const drawH = canvas.height - margin * 2;

      const toX = (x: number) =>
        margin + ((x - PITCH_CROP.xMin) / (PITCH_CROP.xMax - PITCH_CROP.xMin)) * drawW;
      const toY = (y: number) =>
        margin + ((y - PITCH_CROP.yMin) / (PITCH_CROP.yMax - PITCH_CROP.yMin)) * drawH;

      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // 1. Pitch Grass Background
      ctx.fillStyle = TOKENS.bg;
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      // 2. Pitch Markings for Cropped Attacking Third (x: 70-105m, y: 10-60m)
      ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
      ctx.lineWidth = 1 * dpr;

      // Cropped Boundary
      ctx.strokeRect(margin, margin, drawW, drawH);

      // Penalty box: x in [88.5, 105], y in [13.84, 54.16]
      const pBoxX = toX(88.5);
      const pBoxY1 = toY(13.84);
      const pBoxY2 = toY(54.16);
      ctx.strokeRect(pBoxX, pBoxY1, margin + drawW - pBoxX, pBoxY2 - pBoxY1);

      // 6-yard box: x in [99.5, 105], y in [24.84, 43.16]
      const gBoxX = toX(99.5);
      const gBoxY1 = toY(24.84);
      const gBoxY2 = toY(43.16);
      ctx.strokeRect(gBoxX, gBoxY1, margin + drawW - gBoxX, gBoxY2 - gBoxY1);

      // Penalty spot: x = 94.0, y = 34.0
      ctx.fillStyle = "rgba(255, 255, 255, 0.35)";
      ctx.beginPath();
      ctx.arc(toX(94.0), toY(34.0), 2 * dpr, 0, Math.PI * 2);
      ctx.fill();

      // Goal on right line (x = 105m, y in [30.34, 37.66])
      ctx.strokeStyle = "rgba(255, 255, 255, 0.4)";
      ctx.lineWidth = 2 * dpr;
      ctx.beginPath();
      ctx.moveTo(margin + drawW, toY(30.34));
      ctx.lineTo(margin + drawW, toY(37.66));
      ctx.stroke();
      ctx.lineWidth = 1 * dpr;

      // 3. 95.1m Anchor Plane (Dashed Benchmark)
      const anchorPx = toX(95.1);
      ctx.strokeStyle = "rgba(46, 160, 67, 0.4)";
      ctx.lineWidth = 1.2 * dpr;
      ctx.setLineDash([4 * dpr, 4 * dpr]);
      ctx.beginPath();
      ctx.moveTo(anchorPx, margin + 2);
      ctx.lineTo(anchorPx, margin + drawH - 2);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = "rgba(46, 160, 67, 0.85)";
      ctx.font = `${9 * dpr}px ${TOKENS.fontMono}`;
      ctx.fillText("95.1m ANCHOR PLANE", anchorPx - 105 * dpr, margin + 16 * dpr);

      // 4. Render Players from Frame Data
      if (activeFrame && Array.isArray(activeFrame.players)) {
        const defs = activeFrame.players.filter((p) => p.team === "def");
        const atts = activeFrame.players.filter((p) => p.team === "att");

        const cb21 = defs.find((p) => p.id === "21");
        const cb16 = defs.find((p) => p.id === "16");

        // Corridor Void Polygon between CB #21 and CB #16
        if (cb21 && cb16) {
          const cb21Px = toX(cb21.x);
          const cb21Py = toY(cb21.y);
          const cb16Px = toX(cb16.x);
          const cb16Py = toY(cb16.y);

          const isHeld = isCfActive || currentStep === 0;
          ctx.fillStyle = isHeld ? "rgba(46, 160, 67, 0.12)" : "rgba(248, 81, 73, 0.12)";
          ctx.strokeStyle = isHeld ? "rgba(46, 160, 67, 0.5)" : "rgba(248, 81, 73, 0.5)";
          ctx.lineWidth = 1 * dpr;
          ctx.setLineDash([3 * dpr, 3 * dpr]);

          ctx.beginPath();
          ctx.moveTo(cb21Px, cb21Py);
          ctx.lineTo(cb16Px, cb16Py);
          ctx.lineTo(cb16Px - 30 * dpr, cb16Py + 10 * dpr);
          ctx.lineTo(cb21Px - 30 * dpr, cb21Py - 10 * dpr);
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
          ctx.setLineDash([]);

          // Corridor text from JSON readout
          const widthText = activeFrame.corridorWidth ? `${activeFrame.corridorWidth}m` : "-";
          ctx.fillStyle = isHeld ? TOKENS.held : TOKENS.rupture;
          ctx.font = `bold ${9 * dpr}px ${TOKENS.fontMono}`;
          ctx.fillText(
            isHeld ? `${widthText} CLAMPED` : `${widthText} CORRIDOR VOID`,
            (cb21Px + cb16Px) / 2 - 38 * dpr,
            (cb21Py + cb16Py) / 2
          );
        }

        // Draw Defenders
        defs.forEach((p) => {
          const px = toX(p.x);
          const py = toY(p.y);
          const isCb21 = p.id === "21";
          const isHeld = isCfActive || currentStep === 0;
          const color = isCb21 ? (isHeld ? TOKENS.held : TOKENS.rupture) : TOKENS.held;
          const label = isCb21 ? (isHeld ? "CB #21 (HELD)" : "CB #21 (+4.2m)") : `#${p.id}`;

          ctx.save();
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.arc(px, py, 7 * dpr, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = "#FFFFFF";
          ctx.font = `bold ${7.5 * dpr}px ${TOKENS.fontMono}`;
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(p.id, px, py);

          ctx.fillStyle = "rgba(230, 237, 243, 0.85)";
          ctx.font = `${8.5 * dpr}px -apple-system, sans-serif`;
          ctx.textAlign = "center";
          ctx.fillText(label, px, py - 10 * dpr);
          ctx.restore();
        });

        // Draw Attackers
        atts.forEach((p) => {
          const px = toX(p.x);
          const py = toY(p.y);
          const isStriker10 = p.id === "10";
          const color = isStriker10 ? TOKENS.rupture : "#E6EDF3";
          const textColor = isStriker10 ? "#FFFFFF" : "#0B0F14";
          const label = isStriker10
            ? isCfActive
              ? "Striker #10 (OFFSIDE)"
              : "Striker #10"
            : `#${p.id}`;

          ctx.save();
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.arc(px, py, 7 * dpr, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = textColor;
          ctx.font = `bold ${7.5 * dpr}px ${TOKENS.fontMono}`;
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(p.id, px, py);

          ctx.fillStyle = "rgba(230, 237, 243, 0.85)";
          ctx.font = `${8.5 * dpr}px -apple-system, sans-serif`;
          ctx.textAlign = "center";
          ctx.fillText(label, px, py - 10 * dpr);
          ctx.restore();
        });

        // Draw Ball
        if (activeFrame.ball) {
          ctx.fillStyle = "#FFFFFF";
          ctx.beginPath();
          ctx.arc(toX(activeFrame.ball.x), toY(activeFrame.ball.y), 3.5 * dpr, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    };

    render();

    // Resize listener for DPR
    const handleResize = () => {
      if (prefersReducedMotion) {
        render();
      } else {
        if (animId) cancelAnimationFrame(animId);
        animId = requestAnimationFrame(render);
      }
    };

    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      if (animId) cancelAnimationFrame(animId);
    };
  }, [activeFrame, isCfActive, currentStep]);

  // Keyboard navigation support: ArrowLeft & ArrowRight to change steps
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowRight") {
      setCurrentStep((prev) => (prev < 3 ? prev + 1 : 0));
    } else if (e.key === "ArrowLeft") {
      setCurrentStep((prev) => (prev > 0 ? prev - 1 : 3));
    }
  };

  // Readouts strictly from JSON frame fields
  const corridorText = activeFrame?.corridorWidth != null ? `${activeFrame.corridorWidth}m` : "-";
  const offsideText = activeFrame?.offsideState != null ? activeFrame.offsideState : "-";
  const xgText = activeFrame?.xG != null ? `${activeFrame.xG.toFixed(2)}` : "-";
  const isHeld = isCfActive || currentStep === 0;

  return (
    <div
      ref={containerRef}
      tabIndex={0}
      onKeyDown={handleKeyDown}
      style={{
        width,
        background: TOKENS.surface,
        border: `1px solid ${TOKENS.border}`,
        borderRadius: 8,
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
        outline: "none",
        fontFamily: "-apple-system, sans-serif",
      }}
    >
      {/* Header with Title & Badge */}
      <div
        style={{
          padding: "10px 14px",
          background: "#0D131A",
          borderBottom: `1px solid ${TOKENS.border}`,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          fontFamily: TOKENS.fontMono,
          fontSize: 11,
        }}
      >
        <span style={{ color: TOKENS.text }}>Episode 07 · modelled</span>
        <span
          style={{
            color: isHeld ? TOKENS.held : TOKENS.rupture,
            fontWeight: 600,
          }}
        >
          {isHeld
            ? currentStep === 3
              ? "COUNTERFACTUAL do(CB=95.1m)"
              : "BASELINE SHAPE HELD"
            : "UNFORCED STEP-OUT (+4.2m)"}
        </span>
      </div>

      {/* Attacking Third Viewport */}
      <div
        style={{
          position: "relative",
          width: "100%",
          height,
          background: "#090E13",
          overflow: "hidden",
        }}
      >
        <canvas
          ref={canvasRef}
          style={{
            width: "100%",
            height: "100%",
            display: "block",
          }}
          role="img"
          aria-label="Episode 07 attacking third pitch tracking view"
        />
      </div>

      {/* Modelled Readout Footer */}
      {showReadout && (
        <div
          style={{
            padding: "10px 14px",
            background: "#0D131A",
            borderTop: `1px solid ${TOKENS.border}`,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 10,
            fontSize: 12,
            fontFamily: TOKENS.fontMono,
          }}
        >
          <span style={{ color: TOKENS.muted, fontSize: 11 }}>
            Step {currentStep}:{" "}
            {currentStep === 0
              ? "Baseline"
              : currentStep === 1
              ? "Step-Out"
              : currentStep === 2
              ? "Corridor Open"
              : "Intervention"}
          </span>

          <div style={{ display: "flex", gap: 14 }}>
            <span style={{ color: TOKENS.smallText }}>
              Corridor:{" "}
              <strong style={{ color: isHeld ? TOKENS.held : TOKENS.rupture }}>
                {corridorText}
              </strong>
            </span>
            <span style={{ color: TOKENS.smallText }}>
              Offside:{" "}
              <strong style={{ color: isHeld ? TOKENS.held : TOKENS.rupture }}>
                {offsideText}
              </strong>
            </span>
            <span style={{ color: TOKENS.smallText }}>
              xG:{" "}
              <strong style={{ color: isHeld ? TOKENS.held : TOKENS.rupture }}>
                {xgText}
              </strong>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

// Framer Canvas Property Controls
addPropertyControls(Episode07Pitch, {
  frames: {
    type: ControlType.File,
    title: "Frames JSON",
    allowedFileTypes: ["json"],
    defaultValue: "/static/data/episode_07_frames.json",
  },
  cfFrames: {
    type: ControlType.File,
    title: "CF Frames JSON",
    allowedFileTypes: ["json"],
    defaultValue: "/static/data/episode_07_cf_frames.json",
  },
  step: {
    type: ControlType.Enum,
    title: "Scenario Step",
    options: [0, 1, 2, 3],
    optionTitles: [
      "0: Baseline (59:50)",
      "1: Step-Out Rupture",
      "2: Corridor Open (7.3m)",
      "3: Counterfactual do(CB=95m)",
    ],
    defaultValue: 1,
  },
  counterfactual: {
    type: ControlType.Boolean,
    title: "Counterfactual",
    defaultValue: false,
  },
  showReadout: {
    type: ControlType.Boolean,
    title: "Show Readout",
    defaultValue: true,
  },
});
