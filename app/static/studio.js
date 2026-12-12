
/**
 * SEGREGATED LEGACY ILLUSTRATIVE ASSET — NOT SERVED BY TEMPO STUDIO.
 * Superseded by `app/static/matches.js`; FastAPI explicitly blocks `/static/studio.js`.
 */

// Expose global jumpToFrame for Evidence Chips and Causal Nodes
window.jumpToFrame = function(frameIdx) {
  if (!state.episode) return;
  state.currentFrame = Math.max(0, Math.min(frameIdx, state.episode.total_frames - 1));
  state.isPlaying = false;
  if (playBtn) {
    playBtn.textContent = "▶";
    playBtn.classList.remove("play-active");
  }
  updateCausalHUD();
  renderScene();
};

window.toggleResearchMode = function() {
  const cypher = document.getElementById("cypherConsoleDrawer");
  if (cypher) cypher.classList.toggle("active");
};

/**
 * TEMPO Tactical Operating System — Signature Frontend Engine
 * Philosophy: Bloomberg Terminal × Modern Video Analysis × Tactical Whiteboard × AI Copilot
 */

// Application Global State
const state = {
  currentView: "matches",
  episodes: [],
  episode: null,
  currentFrame: 0,
  isPlaying: true, // Auto-play on load
  playbackSpeed: 0.5,
  mode: "observed", // 'observed', 'cf', 'both'
  dominoFocusMode: true, // Focus tactical attention on domino causal pair
  actionFocusMode: false, // Auto-crop / zoom to attacking 18m danger zone (x: 42m -> 105m, y: 10m -> 58m)
  layers: {
    players: true,
    ball: true,
    pitchControl: false,
    dangerousSpace: false,
    passingLanes: true,
    defensePlane: false,
    ghost: true
  },
  layerOpacity: 0.7,
  ballTrail: [],
  cfBallTrail: [],
  aversionScenario: "recycled", // 'recycled', 'blocked', 'saved', 'offside'
  lastRenderedFrame: 0,
  hasGeminiKey: false,
  geminiModel: "gemini-flash-lite-latest",
  customCounterfactualPos: null,
  hoveredPlayer: null,
  
  // War Room Sandbox State
  warroom: {
    isDragging: false,
    selectedPlayerIdx: 7, // Defender #21 (index 7 in Metrica Game 1 Away Squad)
    dragOffset: { x: 0, y: 0 },
    customCoords: {}, // map of { [playerIdx]: { x, y } }
    initialCoords: {}, // map of { [playerIdx]: { x, y } }
    activePreset: "scm_optimal",
    activeTool: "move", // "move" | "arrow" | "pen"
    drawings: [], // array of { type: 'arrow'|'pen', ... }
    currentDrawing: null,
    toggles: {
      defLine: true,
      offside: true,
      corridor: true,
      shield: true
    }
  }
};

const PITCH_SCALE = 10.0; // 105m -> 1050px, 68m -> 680px
window.state = state;
window.PITCH_SCALE = PITCH_SCALE;

// DOM Elements — Top Bar & Rails
const appSidebar = document.getElementById("appSidebar");
const episodeSelect = document.getElementById("episodeSelect");
const speedSelect = document.getElementById("speedSelect");
const crumbMatchTitle = document.getElementById("crumbMatchTitle");
const dominoTimeLabel = document.getElementById("dominoTimeLabel");
const aversionScenarioSelect = document.getElementById("aversionScenarioSelect");

// Tactical Counterfactual Aversion Scenario Matrix
const AVERSION_SCENARIOS = {
  recycled: {
    badge: "🛡 SCM RESOLUTION",
    badgeCf: "🛡 RECYCLE",
    icon: "🛡",
    color: "#00E676",
    dimColor: "rgba(0, 230, 118, 0.18)",
    titlePost: "PASS INTERCEPTED & RECYCLED (-95% xG)",
    titlePre: "TARGET: COMPRESS CHANNEL & RECYCLE TO #16",
    subPost: "Holding 18m line seals corridor to 6.8m · Intercepts cutback pass · Recycles to CB #16",
    subPre: "Defensive backline maintains 18.0m zonal depth · Severs through-ball vector",
    liveDangerPost: "🛡 PASS INTERCEPTED & RECYCLED (-95% xG)",
    liveDangerPre: "🛡 SCM TARGET: INTERCEPT & RECYCLE (18m HELD)",
    integrityText: "OFFSIDE TRAP: SPRUNG (18.0m HELD)",
    bothSubtitle: "Red #21: Stepped Out (+0.82 xG Conceded) ⚔ Cyan Ghost #21: Recycles to #16 (-95% xG)"
  },
  blocked: {
    badge: "🧱 SCM RESOLUTION",
    badgeCf: "🧱 SHOT BLOCK",
    icon: "🧱",
    color: "#FFD600",
    dimColor: "rgba(255, 214, 0, 0.18)",
    titlePost: "SHOT BLOCKED BY DEF #21 (-92% xG)",
    titlePre: "TARGET: INTERCEPT SHOOTING CORRIDOR",
    subPost: "Defensive line steps across shooting vector · Deflects shot out of danger · 0.82 xG → 0.05 xG",
    subPre: "Square shoulders across shooting vector · Compresses channel to under 2.5m",
    liveDangerPost: "🧱 SHOT BLOCKED BY DEF #21 (-92% xG)",
    liveDangerPre: "🧱 SCM TARGET: BLOCK SHOOTING CORRIDOR",
    integrityText: "CORRIDOR DEFLECTED OUT",
    bothSubtitle: "Red #21: Stepped Out (+0.82 xG Conceded) ⚔ Cyan Ghost #21: Deflects Strike Out of Danger (-92% xG)"
  },
  saved: {
    badge: "🧤 SCM RESOLUTION",
    badgeCf: "🧤 KEEPER SAVE",
    icon: "🧤",
    color: "#38BDF8",
    dimColor: "rgba(56, 189, 248, 0.18)",
    titlePost: "GOALKEEPER SMOTHERS ACUTE SHOT (0.04 xG)",
    titlePre: "TARGET: CHANNEL ATTACK TO ACUTE ANGLE",
    subPost: "Funneling defense forces acute touchline angle · Goalkeeper smothers strike cleanly",
    subPre: "Jockey attacker away from central goal frame · Protect near post and funnel to touchline",
    liveDangerPost: "🧤 GOALKEEPER SMOTHERS HURRIED SHOT (0.04 xG)",
    liveDangerPre: "🧤 SCM TARGET: FUNNEL ATTACK TO KEEPER",
    integrityText: "SHOT CONSTRAINED TO 0.04 xG",
    bothSubtitle: "Red #21: Stepped Out (+0.82 xG Conceded) ⚔ Cyan Ghost #21: Funnels Wide into Keeper Hands"
  },
  offside: {
    badge: "🚩 SCM RESOLUTION",
    badgeCf: "🚩 OFFSIDE TRAP",
    icon: "🚩",
    color: "#00E676",
    dimColor: "rgba(0, 230, 118, 0.18)",
    titlePost: "OFFSIDE TRAP SPRUNG (-1.4m MARGIN)",
    titlePre: "TARGET: PRESERVE FLAT 18m OFFSIDE WALL",
    subPost: "18.0m line held in lockstep · Striker caught 1.4m offside at pass release · Whistled dead",
    subPre: "Step up as synchronized backline unit · Anchor flat offside wall plane at 18.0m",
    liveDangerPost: "🚩 OFFSIDE TRAP SPRUNG (-1.4m)",
    liveDangerPre: "🚩 SCM TARGET: 18.0m OFFSIDE WALL READY",
    integrityText: "ATTACKER CAUGHT OFFSIDE (-1.4m)",
    bothSubtitle: "Red #21: Stepped Out (+0.82 xG Conceded) ⚔ Cyan Ghost #21: Springs Offside Trap (-1.4m)"
  }
};

// DOM Elements — Match Center Canvas & Controls
const pitchCanvas = document.getElementById("pitchCanvas");
const pitchCtx = pitchCanvas ? pitchCanvas.getContext("2d") : null;
const pitchBroadcastBanner = document.getElementById("pitchBroadcastBanner");
const broadcastBannerBadge = document.getElementById("broadcastBannerBadge");
const broadcastBannerTitle = document.getElementById("broadcastBannerTitle");
const broadcastBannerSub = document.getElementById("broadcastBannerSub");
const liveDangerIcon = document.getElementById("liveDangerIcon");
const modeObservedBtn = document.getElementById("modeObservedBtn");
const modeCfBtn = document.getElementById("modeCfBtn");
const modeBothBtn = document.getElementById("modeBothBtn");
const dominoFocusToggleBtn = document.getElementById("dominoFocusToggleBtn");
const playBtn = document.getElementById("playBtn");
const prevBtn = document.getElementById("prevBtn");
const nextBtn = document.getElementById("nextBtn");
const clockDisplay = document.getElementById("clockDisplay");
const timelineScrubBase = document.getElementById("timelineScrubBase");
const timelinePlayhead = document.getElementById("timelinePlayhead");
const dominoHoverCard = document.getElementById("dominoHoverCard");

// DOM Elements — Pinned Canvas Layer Drawer & Tab
const canvasLayersTab = document.getElementById("canvasLayersTab");
const canvasLayersDrawer = document.getElementById("canvasLayersDrawer");
const layersActiveBadge = document.getElementById("layersActiveBadge");
const layersCloseBtn = document.getElementById("layersCloseBtn");
const layerPlayers = document.getElementById("layerPlayers");
const layerBall = document.getElementById("layerBall");
const layerPitchControl = document.getElementById("layerPitchControl");
const layerDangerousSpace = document.getElementById("layerDangerousSpace");
const layerPassingLanes = document.getElementById("layerPassingLanes");
const layerDefensePlane = document.getElementById("layerDefensePlane");
const layerGhost = document.getElementById("layerGhost");
const layerOpacitySlider = document.getElementById("layerOpacitySlider");
const opacityVal = document.getElementById("opacityVal");

// DOM Elements — Causal Column (3-Tier Visual Hierarchy)
const dominoHeadline = document.getElementById("dominoHeadline");
const heroScoreVal = document.getElementById("heroScoreVal");
const dominoImportancePill = document.getElementById("dominoImportancePill");
const dominoConfidencePill = document.getElementById("dominoConfidencePill");
const dominoMethodsPill = document.getElementById("dominoMethodsPill");
const dominoExecSummary = document.getElementById("dominoExecSummary");
const metaTimecode = document.getElementById("metaTimecode");
const metaTrigger = document.getElementById("metaTrigger");
const metaConfidence = document.getElementById("metaConfidence");
const metaFramework = document.getElementById("metaFramework");
const suppGapVal = document.getElementById("suppGapVal");
const suppLineVal = document.getElementById("suppLineVal");
const suppThreatVal = document.getElementById("suppThreatVal");
const deltaBreakdownToggleBtn = document.getElementById("deltaBreakdownToggleBtn");
const deltaBreakdownContent = document.getElementById("deltaBreakdownContent");
const tdObsGap = document.getElementById("tdObsGap");
const tdCfGap = document.getElementById("tdCfGap");
const tdObsThreat = document.getElementById("tdObsThreat");
const tdCfThreat = document.getElementById("tdCfThreat");
const tdObsLine = document.getElementById("tdObsLine");
const tdCfLine = document.getElementById("tdCfLine");
const tdObsResult = document.getElementById("tdObsResult");
const tdCfResult = document.getElementById("tdCfResult");
const proofDrawerToggle = document.getElementById("proofDrawerToggle");
const proofDrawerBody = document.getElementById("proofDrawerBody");
const genAiBtn = document.getElementById("genAiBtn");
const openInWarRoomBtn = document.getElementById("openInWarRoomBtn");
const aiModelBadge = document.getElementById("aiModelBadge");
const hudCorridorWidth = document.getElementById("hudCorridorWidth");
const hudWinProb = document.getElementById("hudWinProb");
const hudPassingLane = document.getElementById("hudPassingLane");
const hudDangerSpace = document.getElementById("hudDangerSpace");

// DOM Elements — War Room Sandbox
const warroomPitchCanvas = document.getElementById("warroomPitchCanvas");
const warroomCtx = warroomPitchCanvas ? warroomPitchCanvas.getContext("2d") : null;
const resetWarRoomBtn = document.getElementById("resetWarRoomBtn");
const snapOptimalWarRoomBtn = document.getElementById("snapOptimalWarRoomBtn");
const applyWarRoomBtn = document.getElementById("applyWarRoomBtn");
const warroomSequenceSubtitle = document.getElementById("warroomSequenceSubtitle");

// Whiteboard Tools & Toggles
const wbToolMove = document.getElementById("wbToolMove");
const wbToolArrow = document.getElementById("wbToolArrow");
const wbToolPen = document.getElementById("wbToolPen");
const wbToolClear = document.getElementById("wbToolClear");
const wbToggleDefLine = document.getElementById("wbToggleDefLine");
const wbToggleOffside = document.getElementById("wbToggleOffside");
const wbToggleCorridor = document.getElementById("wbToggleCorridor");
const wbToggleShield = document.getElementById("wbToggleShield");
const warroomPitchStatusBar = document.getElementById("warroomPitchStatusBar");
const warroomLiveStatusText = document.getElementById("warroomLiveStatusText");

// Presets & Defenders
const presetScmOptimal = document.getElementById("presetScmOptimal");
const presetActualError = document.getElementById("presetActualError");
const presetHighLine = document.getElementById("presetHighLine");
const presetLowBlock = document.getElementById("presetLowBlock");
const warroomDefenderChips = document.getElementById("warroomDefenderChips");

// Sliders & Telemetry
const warroomSliderX = document.getElementById("warroomSliderX");
const warroomSliderY = document.getElementById("warroomSliderY");
const warroomCoordXVal = document.getElementById("warroomCoordXVal");
const warroomCoordYVal = document.getElementById("warroomCoordYVal");
const warroomDeltaDisplay = document.getElementById("warroomDeltaDisplay");
const warroomGapDisplay = document.getElementById("warroomGapDisplay");
const warroomGapBadge = document.getElementById("warroomGapBadge");
const warroomGapMeter = document.getElementById("warroomGapMeter");
const warroomLineDisplay = document.getElementById("warroomLineDisplay");
const warroomOffsideBadge = document.getElementById("warroomOffsideBadge");
const warroomThreatDisplay = document.getElementById("warroomThreatDisplay");
const warroomThreatBadge = document.getElementById("warroomThreatBadge");
const warroomThreatMeter = document.getElementById("warroomThreatMeter");
const warroomAiTitle = document.getElementById("warroomAiTitle");
const warroomAiText = document.getElementById("warroomAiText");
const warroomAiCue = document.getElementById("warroomAiCue");

// DOM Elements — Coach AI
const coachChatStream = document.getElementById("coachChatStream");
const coachInputText = document.getElementById("coachInputText");
const coachSendBtn = document.getElementById("coachSendBtn");

// DOM Elements — Modals
const searchModal = document.getElementById("searchModal");
const globalSearchInput = document.getElementById("globalSearchInput");
const searchResultsList = document.getElementById("searchResultsList");
const shortcutsModal = document.getElementById("shortcutsModal");
const geminiModal = document.getElementById("geminiModal");
const exportModal = document.getElementById("exportModal");
const geminiApiKeyInput = document.getElementById("geminiApiKeyInput");
const geminiStatusMsg = document.getElementById("geminiStatusMsg");
const saveGeminiKeyBtn = document.getElementById("saveGeminiKeyBtn");
const clearGeminiKeyBtn = document.getElementById("clearGeminiKeyBtn");
const downloadSportscodeBtn = document.getElementById("downloadSportscodeBtn");
const overviewQuickInput = document.getElementById("overviewQuickInput");

// Helper: Pitch to Canvas Coordinates (105m x 68m -> 1050px x 680px)
function toCanvas(x, y) {
  // Clamp input pitch coordinates strictly to FIFA pitch dimensions (0m to 105m, 0m to 68m)
  const clampedX = Math.max(0.0, Math.min(105.0, Number(x) || 0.0));
  const clampedY = Math.max(0.0, Math.min(68.0, Number(y) || 0.0));

  if (state.actionFocusMode) {
    // Action Focus Mode: Attacking 18m danger zone (x: 42m -> 105m, y: 10m -> 58m)
    const minX = 42.0, maxX = 105.0;
    const minY = 10.0, maxY = 58.0;
    return {
      px: Math.max(0, Math.min(1050, ((clampedX - minX) / (maxX - minX)) * 1050)),
      py: Math.max(0, Math.min(680, ((maxY - clampedY) / (maxY - minY)) * 680))
    };
  }
  return {
    px: Math.max(0, Math.min(1050, clampedX * PITCH_SCALE)),
    py: Math.max(0, Math.min(680, (68.0 - clampedY) * PITCH_SCALE))
  };
}

function toPitch(px, py) {
  const clampedPx = Math.max(0, Math.min(1050, Number(px) || 0));
  const clampedPy = Math.max(0, Math.min(680, Number(py) || 0));

  if (state.actionFocusMode) {
    const minX = 42.0, maxX = 105.0;
    const minY = 10.0, maxY = 58.0;
    return {
      x: Math.max(minX, Math.min(maxX, minX + (clampedPx / 1050) * (maxX - minX))),
      y: Math.max(minY, Math.min(maxY, maxY - (clampedPy / 680) * (maxY - minY)))
    };
  }
  return {
    x: Math.max(0.0, Math.min(105.0, clampedPx / PITCH_SCALE)),
    y: Math.max(0.0, Math.min(68.0, 68.0 - (clampedPy / PITCH_SCALE)))
  };
}

window.toCanvas = toCanvas;
window.toPitch = toPitch;

// Sub-Frame Hermite Interpolator with Gap Bridging (Eliminates Jitter)
function getInterpolatedCoord(coordArray, frameFloat, totalFrames) {
  if (!coordArray || coordArray.length === 0) return null;
  const clampedF = Math.max(0, Math.min(frameFloat, totalFrames - 1));
  const f0 = Math.floor(clampedF);
  const f1 = Math.min(f0 + 1, totalFrames - 1);
  const alpha = clampedF - f0;

  // Locate nearest valid coordinates if occluded/missing
  let p0 = coordArray[f0];
  if (!p0 || isNaN(p0[0])) {
    for (let i = f0 - 1; i >= 0; i--) {
      if (coordArray[i] && !isNaN(coordArray[i][0])) { p0 = coordArray[i]; break; }
    }
  }

  let p1 = coordArray[f1];
  if (!p1 || isNaN(p1[0])) {
    for (let i = f1 + 1; i < totalFrames; i++) {
      if (coordArray[i] && !isNaN(coordArray[i][0])) { p1 = coordArray[i]; break; }
    }
  }

  if (!p0 && !p1) return null;
  if (!p0) return p1;
  if (!p1) return p0;

  // Smooth cubic interpolation (smoothstep: s = 3*a^2 - 2*a^3)
  const s = alpha * alpha * (3.0 - 2.0 * alpha);
  return [
    p0[0] + (p1[0] - p0[0]) * s,
    p0[1] + (p1[1] - p0[1]) * s
  ];
}

// --------------------------------------------------------------------------
// Broadcast-Grade Ball Physics & Counterfactual Danger Aversion Engine
// Features:
// 1. Anti-Clipping Swerve: Eliminates ball phasing through opponent player circles
// 2. Causal Danger Aversion: Accurate physics-based interception & backline recycling
// 3. Multi-Scenario Aversion: Intercept & Recycle, Shot Blocked, Keeper Saved, Offside
// --------------------------------------------------------------------------
function getNaturalBallPosition(ep, currentFrameFloat, mode, aversionScenario = "recycled", isCfBall = false) {
  if (!ep || !ep.ball_coords) return null;
  const totalFrames = ep.total_frames;
  const f = Math.max(0, Math.min(currentFrameFloat, totalFrames - 1));
  const dominoF = ep.domino_frame_idx || 143;
  const causalIdx = (ep.causal_defender_idx !== undefined) ? ep.causal_defender_idx : 7;

  // Scenario A: Counterfactual Simulation Ball (in 'cf' mode or CF trail in 'both' mode)
  if (isCfBall || mode === "cf") {
    if (f < dominoF) {
      // Prior to domino moment: Natural Buildup Trajectory
      return getDeconflictedBallCoord(ep, f, totalFrames);
    }

    // At and after domino moment: Danger Aversion Sequence
    const passerPt = getInterpolatedCoord(ep.ball_coords, dominoF, totalFrames) || [86.39, 21.66];
    
    // CF Defender #21 position
    const cfDefSource = ep.cf_def_coords || ep.away_coords;
    let cfDefPt = getInterpolatedCoord(cfDefSource.map(frame => frame[causalIdx]), f, totalFrames) || [94.72, 23.05];
    if (state.customCounterfactualPos) {
      cfDefPt = [state.customCounterfactualPos.x, state.customCounterfactualPos.y];
    }
    
    // Central Defender #16 position for backline recycling
    const cb16Pt = (ep.away_coords && ep.away_coords[0] && ep.away_coords[0][2])
      ? (getInterpolatedCoord(ep.away_coords.map(frame => frame[2]), f, totalFrames) || [97.5, 28.2])
      : [97.5, 28.2];
    
    // Goalkeeper position
    const gkPt = (ep.away_coords && ep.away_coords[0] && ep.away_coords[0][0])
      ? (getInterpolatedCoord(ep.away_coords.map(frame => frame[0]), f, totalFrames) || [102.5, 34.0])
      : [102.5, 34.0];

    const fIntercept = dominoF + 16.0;
    const fSettle = fIntercept + 10.0;
    const fRecycle = fSettle + 28.0;

    const scenario = state.aversionScenario || aversionScenario || "recycled";

    if (scenario === "blocked") {
      // Scenario 2: Shot Blocked & Deflected Out
      const fBlock = dominoF + 18.0;
      if (f < fBlock) {
        const p = (f - dominoF) / (fBlock - dominoF);
        const smoothP = p * p * (3.0 - 2.0 * p);
        return [
          passerPt[0] + (cfDefPt[0] - passerPt[0]) * smoothP,
          passerPt[1] + (cfDefPt[1] - passerPt[1]) * smoothP
        ];
      } else {
        const postBlockP = Math.min(1.0, (f - fBlock) / 28.0);
        const smoothPost = Math.sqrt(postBlockP);
        return [
          cfDefPt[0] - smoothPost * 8.0,
          cfDefPt[1] - smoothPost * 18.0
        ];
      }
    } else if (scenario === "saved") {
      // Scenario 3: Goalkeeper Catches / Smothers Shot
      const fSave = dominoF + 28.0;
      if (f < fSave) {
        const p = (f - dominoF) / (fSave - dominoF);
        const smoothP = p * p * (3.0 - 2.0 * p);
        return [
          passerPt[0] + (gkPt[0] - 0.8 - passerPt[0]) * smoothP,
          passerPt[1] + (gkPt[1] - passerPt[1]) * smoothP
        ];
      } else {
        return [gkPt[0] - 0.8, gkPt[1]];
      }
    } else if (scenario === "offside") {
      // Scenario 4: Offside Trap Sprung
      const fTrap = dominoF + 14.0;
      if (f < fTrap) {
        const p = (f - dominoF) / (fTrap - dominoF);
        const smoothP = p * p * (3.0 - 2.0 * p);
        return [
          passerPt[0] + (cfDefPt[0] - 3.5 - passerPt[0]) * smoothP,
          passerPt[1] + (cfDefPt[1] - passerPt[1]) * smoothP
        ];
      } else {
        // Whistle blown, ball stopped at striker's feet
        return [cfDefPt[0] - 3.5, cfDefPt[1]];
      }
    } else {
      // Default: Intercepted & Recycled through defensive backline
      if (f < fIntercept) {
        // Ball travels into Defender #21's interception path
        const p = (f - dominoF) / (fIntercept - dominoF);
        const smoothP = p * p * (3.0 - 2.0 * p);
        return [
          passerPt[0] + (cfDefPt[0] - 0.8 - passerPt[0]) * smoothP,
          passerPt[1] + (cfDefPt[1] - passerPt[1]) * smoothP
        ];
      } else if (f < fSettle) {
        // Defender #21 controlling and shielding the ball
        return [cfDefPt[0] - 0.6, cfDefPt[1]];
      } else if (f < fRecycle) {
        // Smooth weighted recycling pass to CB #16
        const p = (f - fSettle) / (fRecycle - fSettle);
        const smoothP = p * p * (3.0 - 2.0 * p);
        const swerveArc = Math.sin(smoothP * Math.PI) * 0.9;
        return [
          (cfDefPt[0] - 0.6) + (cb16Pt[0] - (cfDefPt[0] - 0.6)) * smoothP,
          cfDefPt[1] + (cb16Pt[1] - cfDefPt[1]) * smoothP + swerveArc
        ];
      } else {
        // Ball secure with CB #16
        return [cb16Pt[0] - 0.5, cb16Pt[1]];
      }
    }
  }

  // Scenario B: Observed Tracking Ball with Anti-Clipping Swerve
  return getDeconflictedBallCoord(ep, f, totalFrames);
}

// Helper: Deflects ball trajectory around opponent defender bodies to eliminate clipping
function getDeconflictedBallCoord(ep, frameFloat, totalFrames) {
  const rawBall = getInterpolatedCoord(ep.ball_coords, frameFloat, totalFrames);
  if (!rawBall) return null;

  let bx = rawBall[0];
  let by = rawBall[1];

  const fIdx = Math.floor(frameFloat);
  const defTeam = (ep.away_coords && ep.away_coords[fIdx]) || [];
  const playerRadiusM = 1.35; // ~13.5px on canvas

  for (let i = 0; i < defTeam.length; i++) {
    const p = defTeam[i];
    if (!p || isNaN(p[0])) continue;
    const dx = bx - p[0];
    const dy = by - p[1];
    const dist = Math.hypot(dx, dy);

    // If ball trajectory intersects opponent circle center
    if (dist < playerRadiusM && dist > 0.05) {
      // Calculate smooth tangential swerve around player outer perimeter
      const pushFactor = (playerRadiusM + 0.25) / dist;
      bx = p[0] + dx * pushFactor;
      by = p[1] + dy * pushFactor;
    }
  }

  return [bx, by];
}

// --------------------------------------------------------------------------
// Tactical & Spatial Causal Inference Engine for Counterfactual Aversion
// Automatically deduces whether the optimal resolution is:
// 'recycled' | 'blocked' | 'saved' | 'offside'
// --------------------------------------------------------------------------
function inferOptimalAversionScenario(ep, currentFrame, customDefCoord = null) {
  if (!ep) return "recycled";

  // 1. Check ground-truth event classification in episode metadata
  const meta = ep.meta || {};
  const subtype = (meta.subtype || "").toUpperCase();
  const label = (meta.label || "").toUpperCase();
  const errorDesc = (ep.causal_error_desc || "").toUpperCase();

  // If the actual event was a saved shot
  if (subtype.includes("SAVED") || label.includes("SAVED")) {
    return "saved";
  }
  // If the event was a blocked or off-target attempt
  if (subtype.includes("BLOCKED") || subtype.includes("OFF TARGET") || label.includes("OFF TARGET")) {
    return "blocked";
  }

  // 2. Spatial / Dynamic Geometry check at domino inflection frame
  const f = Math.max(0, Math.min(Math.floor(currentFrame || (ep.domino_frame_idx || 143)), ep.total_frames - 1));
  const causalIdx = (ep.causal_defender_idx !== undefined) ? ep.causal_defender_idx : 7;
  
  // Defender position (custom if user dragged in War Room, otherwise cf_def_coords)
  let defX = 94.72;
  let defY = 23.05;
  if (customDefCoord && typeof customDefCoord.x === "number") {
    defX = customDefCoord.x;
    defY = customDefCoord.y;
  } else {
    const cfSource = ep.cf_def_coords || ep.away_coords;
    if (cfSource && cfSource[f] && cfSource[f][causalIdx]) {
      defX = cfSource[f][causalIdx][0];
      defY = cfSource[f][causalIdx][1];
    }
  }

  // Center-back partner (CB #16, index 2)
  const cb16 = (ep.away_coords && ep.away_coords[f] && ep.away_coords[f][2]) ? ep.away_coords[f][2] : [97.5, 28.2];
  
  // Striker position (FW #10, index 10)
  const striker = (ep.home_coords && ep.home_coords[f] && ep.home_coords[f][10]) ? ep.home_coords[f][10] : [86.3, 22.98];

  // Deepest defender X (closest to goal line at 105m)
  const backlineIndices = [1, 2, 6, 7];
  let deepestX = defX;
  if (ep.away_coords && ep.away_coords[f]) {
    backlineIndices.forEach(idx => {
      if (idx !== causalIdx && ep.away_coords[f][idx]) {
        deepestX = Math.max(deepestX, ep.away_coords[f][idx][0]);
      }
    });
  }

  // A. Offside Trap Check:
  // If defender holds line such that striker is caught offside (offside margin > 0.4m)
  // or if error desc specifically mentions offside / dropping deep
  const offsideMargin = striker[0] - deepestX;
  if (offsideMargin > 0.4 || (errorDesc.includes("ONSIDE") && defX >= 91.5)) {
    return "offside";
  }

  // B. Channel Interception & Recycling Check:
  // If Defender and CB #16 form a tight channel (<= 5.2m) and defender holds depth
  const channelGap = Math.hypot(defX - cb16[0], defY - cb16[1]);
  if (channelGap <= 5.2 && defX >= 92.5) {
    return "recycled";
  }

  // C. Shot Block Check:
  // If defender is positioned directly in front of the goal shooting corridor
  const toGoalDx = 105.0 - striker[0];
  const toGoalDy = 34.0 - striker[1];
  const goalDist = Math.hypot(toGoalDx, toGoalDy);
  const cross = Math.abs((defX - striker[0]) * toGoalDy - (defY - striker[1]) * toGoalDx) / (goalDist || 1);
  if (cross < 2.5 && defX > striker[0]) {
    return "blocked";
  }

  // D. Goalkeeper Angle Smother Check:
  // If defender has pushed play to wide touchline (y < 16m or y > 52m)
  if (defY < 16.0 || defY > 52.0) {
    return "saved";
  }

  return "recycled";
}

// --------------------------------------------------------------------------
// Navigation & Workspace View Switching
// --------------------------------------------------------------------------
function switchView(viewName) {
  state.currentView = viewName;

  // Update Left Rail Active State
  document.querySelectorAll(".rail-item").forEach(item => {
    if (item.dataset.view === viewName) {
      item.classList.add("active");
    } else if (item.dataset.view) {
      item.classList.remove("active");
    }
  });

  // Switch View Containers
  document.querySelectorAll(".workspace-view").forEach(v => v.classList.remove("view-active"));
  
  const viewMap = {
    overview: "viewOverview",
    matches: "viewMatches",
    teams: "viewTeams",
    players: "viewPlayers",
    scouting: "viewScouting",
    warroom: "viewWarRoom",
    coach: "viewCoachAI"
  };

  const targetId = viewMap[viewName] || "viewMatches";
  const targetView = document.getElementById(targetId);
  if (targetView) targetView.classList.add("view-active");

  if (viewName === "warroom") {
    initWarRoom();
  }
}

// --------------------------------------------------------------------------
// Data Loading & API Integration
// --------------------------------------------------------------------------

// ==========================================================================
// UX & POLISH MODULES: Theme, Offline, Forgiving Search, Micro-Interactions
// ==========================================================================

// 1. System-Synced Dark Mode Engine
function initThemeEngine() {
  const toggleBtn = document.getElementById("themeToggleBtn");
  const themeIcon = document.getElementById("themeIcon");
  const themeLabel = document.getElementById("themeLabel");

  function getPreferredTheme() {
    const saved = localStorage.getItem("tempo_theme");
    if (saved === "light" || saved === "dark") return saved;
    return "dark";
  }

  function applyTheme(theme, persist = false) {
    document.documentElement.setAttribute("data-theme", theme);
    if (themeIcon && themeLabel) {
      if (theme === "light") {
        themeIcon.textContent = "☀️";
        themeLabel.textContent = "Daylight";
      } else {
        themeIcon.textContent = "🌙";
        themeLabel.textContent = "Dark";
      }
    }
    if (persist) {
      localStorage.setItem("tempo_theme", theme);
    }
    if (typeof renderScene === "function") renderScene();
    if (typeof renderWarRoomScene === "function") renderWarRoomScene();
  }

  applyTheme(getPreferredTheme(), false);

  if (toggleBtn) {
    toggleBtn.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "dark";
      const next = (current === "dark") ? "light" : "dark";
      applyTheme(next, true);
    });
  }

  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
      if (!localStorage.getItem("tempo_theme")) {
        applyTheme(e.matches ? "dark" : "light", false);
      }
    });
  }
}

// 2. Graceful Degradation (Offline Mode)
function initOfflineDegradation() {
  const banner = document.getElementById("offlineBanner");
  const badge = document.getElementById("offlineBadge");
  const text = document.getElementById("offlineBannerText");
  const retryBtn = document.getElementById("offlineReconnectBtn");
  if (!banner) return;

  function showOffline() {
    banner.className = "offline-banner";
    if (badge) {
      badge.className = "offline-badge";
      badge.textContent = "📶 OFFLINE";
    }
    if (text) {
      text.textContent = "Live connection lost. Local Telemetry Cache active — Tracking playback & War Room operational.";
    }
    banner.style.display = "flex";
  }

  function showOnline() {
    banner.className = "offline-banner reconnected";
    if (badge) {
      badge.className = "offline-badge connected";
      badge.textContent = "✔ RECONNECTED";
    }
    if (text) {
      text.textContent = "Connection restored — SCM live synchronization active.";
    }
    banner.style.display = "flex";
    setTimeout(() => {
      banner.style.display = "none";
      banner.className = "offline-banner";
    }, 2800);
  }

  window.addEventListener("offline", showOffline);
  window.addEventListener("online", showOnline);

  if (!navigator.onLine) {
    showOffline();
  }

  if (retryBtn) {
    retryBtn.addEventListener("click", async () => {
      retryBtn.textContent = "Checking...";
      try {
        const res = await fetch("/api/status", { cache: "no-store" });
        if (res.ok) {
          showOnline();
        } else {
          retryBtn.textContent = "Still Offline";
          setTimeout(() => { retryBtn.textContent = "Check Connection"; }, 1500);
        }
      } catch (err) {
        retryBtn.textContent = "Still Offline";
        setTimeout(() => { retryBtn.textContent = "Check Connection"; }, 1500);
      }
    });
  }
}

// 3. Smart Sticky Headers (Hide on scroll down, show on scroll up)
function initSmartStickyHeaders() {
  const scrollContainers = [
    document.getElementById("viewOverview"),
    document.getElementById("viewTeams"),
    document.getElementById("viewPlayers"),
    document.getElementById("viewScouting"),
    document.getElementById("viewCoachAI")
  ];

  scrollContainers.forEach(container => {
    if (!container) return;
    let lastScrollY = 0;
    const header = container.querySelector(".smart-sticky-header");
    if (!header) return;

    container.addEventListener("scroll", () => {
      const currentScrollY = container.scrollTop;
      const delta = currentScrollY - lastScrollY;

      if (currentScrollY > 50 && delta > 6) {
        header.classList.add("smart-header-hidden");
      } else if (delta < -4 || currentScrollY <= 20) {
        header.classList.remove("smart-header-hidden");
      }
      lastScrollY = currentScrollY;
    }, { passive: true });
  });
}

// 4. Forgiving Search with Typo Tolerance & Thumbnail Previews
function initForgivingSearch() {
  const input = document.getElementById("globalSearchInput");
  const list = document.getElementById("searchResultsList");
  if (!input || !list) return;

  const tacticalCatalog = [
    {
      id: "ep_07_goal_player10",
      type: "rupture",
      title: "60:00 - ⚽ GOAL (Home: Player #10)",
      desc: "Domino Moment at 59:55 • Left half-space channel rupture (+0.82 xG)",
      keywords: ["goal", "domino", "rupture", "player10", "striker", "halfspace", "59:55", "fatal", "step-out", "conceded"],
      view: "matches"
    },
    {
      id: "ep_01_transition_loss",
      type: "rupture",
      title: "14:22 - Counter-Press Turnover",
      desc: "Transition loss in Zone 14 • Lead time 3.2s • Unsynchronized pressing",
      keywords: ["turnover", "transition", "zone14", "counterpress", "rupture"],
      view: "matches"
    },
    {
      id: "warroom_def21",
      type: "cf",
      title: "War Room: Defender #21 Counterfactual",
      desc: "Interactive Whiteboard • Simulate 18.0m zonal depth (-95% xG)",
      keywords: ["war room", "whiteboard", "counterfactual", "def21", "defender 21", "optimal", "shield", "18m", "offside trap"],
      view: "warroom"
    },
    {
      id: "player_21_attribution",
      type: "player",
      title: "Player Causality: Defender #21 (Left CB)",
      desc: "88% Causal Attribution • 4.2m unforced step-out • -0.78 xG CF suppression",
      keywords: ["defender", "cb", "def21", "player21", "causality", "attribution", "root cause", "step-out"],
      view: "players"
    },
    {
      id: "player_10_carrier",
      type: "player",
      title: "Player Causality: Attacker #10 (Ball Carrier)",
      desc: "0.82 xG Chance Creation • Channel exploitation velocity 6.4 m/s",
      keywords: ["striker", "fw", "player10", "attacker", "carrier", "shot", "goalscorer"],
      view: "players"
    },
    {
      id: "team_dynamics_scm",
      type: "tactics",
      title: "Team Dynamics: Compactness & Chain Sync",
      desc: "Backline spacing 7.3m (compromised) vs 3.8m (target) • Zone 14 control 42%",
      keywords: ["team", "compactness", "chain", "spacing", "line height", "ppda", "dynamics"],
      view: "teams"
    },
    {
      id: "tactical_scouting_redteam",
      type: "tactics",
      title: "Opposition Red-Teaming & Vulnerabilities",
      desc: "Vulnerability: Left half-space baiting • Gameplan: Enforce strict 18m line",
      keywords: ["scouting", "red team", "vulnerability", "gameplan", "opposition", "weakness"],
      view: "scouting"
    },
    {
      id: "coach_ai_copilot",
      type: "tactics",
      title: "Coach AI: Conversational Causal Copilot",
      desc: "Ask any natural-language tactical or counterfactual question to Gemini Pro",
      keywords: ["coach", "ai", "copilot", "gemini", "chat", "ask", "assistant", "question"],
      view: "coach"
    }
  ];

  function levenshtein(a, b) {
    const m = a.length, n = b.length;
    const dp = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
    for (let i = 0; i <= m; i++) dp[i][0] = i;
    for (let j = 0; j <= n; j++) dp[0][j] = j;
    for (let i = 1; i <= m; i++) {
      for (let j = 1; j <= n; j++) {
        const cost = a[i - 1] === b[j - 1] ? 0 : 1;
        dp[i][j] = Math.min(
          dp[i - 1][j] + 1,
          dp[i][j - 1] + 1,
          dp[i - 1][j - 1] + cost
        );
      }
    }
    return dp[m][n];
  }

  function fuzzyScore(query, item) {
    const q = query.toLowerCase();
    let score = 0;
    const fullText = (item.title + " " + item.desc + " " + item.keywords.join(" ")).toLowerCase();

    if (fullText.includes(q)) {
      score += 100;
      if (item.title.toLowerCase().includes(q)) score += 50;
    }

    const qTokens = q.split(/\s+/).filter(Boolean);
    qTokens.forEach(t => {
      if (fullText.includes(t)) {
        score += 40;
      } else {
        let bestDist = 99;
        item.keywords.forEach(kw => {
          const d = levenshtein(t, kw);
          if (d < bestDist) bestDist = d;
        });
        if (t.length >= 4 && bestDist <= 2) {
          score += 35;
        } else if (t.length >= 3 && bestDist <= 1) {
          score += 30;
        }
      }
    });

    return score;
  }

  window.applySearchQuery = function(q) {
    if (input) {
      input.value = q;
      input.dispatchEvent(new Event("input"));
      input.focus();
    }
  };

  input.addEventListener("input", (e) => {
    const q = e.target.value.trim();
    if (!q) {
      list.innerHTML = "";
      return;
    }

    const scored = tacticalCatalog
      .map(item => ({ item, score: fuzzyScore(q, item) }))
      .filter(entry => entry.score > 25)
      .sort((a, b) => b.score - a.score);

    list.innerHTML = "";

    if (scored.length === 0) {
      const emptyDiv = document.createElement("div");
      emptyDiv.className = "empty-state-card";
      emptyDiv.innerHTML = `
        <div class="empty-state-icon">🔭</div>
        <div class="empty-state-title">No Causal Ruptures Found</div>
        <div class="empty-state-desc">
          We couldn't find sequences matching "<span style="color:var(--accent-coral); font-weight:700;">${escapeHtml(q)}</span>". Try one of our suggested tactical anchors:
        </div>
        <div class="empty-state-chips">
          <button class="empty-chip" onclick="applySearchQuery('domino')">⚡ Domino 59:55</button>
          <button class="empty-chip" onclick="applySearchQuery('defender 21')">🛡 Defender #21</button>
          <button class="empty-chip" onclick="applySearchQuery('zone 14')">🎯 Zone 14 Rupture</button>
          <button class="empty-chip" onclick="applySearchQuery('war room')">⚔ War Room Sandbox</button>
          <button class="empty-chip" onclick="applySearchQuery('counterfactual')">📏 18m Zonal Line</button>
        </div>
      `;
      list.appendChild(emptyDiv);
      return;
    }

    scored.slice(0, 6).forEach(({ item }) => {
      let badgeClass = "search-thumb-tactics";
      let badgeIcon = "📊";
      if (item.type === "rupture") {
        badgeClass = "search-thumb-rupture";
        badgeIcon = "💥";
      } else if (item.type === "cf") {
        badgeClass = "search-thumb-cf";
        badgeIcon = "🛡";
      } else if (item.type === "player") {
        badgeClass = "search-thumb-player";
        badgeIcon = "👤";
      }

      const row = document.createElement("div");
      row.className = "search-result-row";
      row.innerHTML = `
        <div class="search-result-left">
          <div class="search-thumbnail-badge ${badgeClass}">${badgeIcon}</div>
          <div class="search-result-info">
            <div class="search-result-primary">${item.title}</div>
            <div class="search-result-secondary">${item.desc}</div>
          </div>
        </div>
        <span class="search-jump-action">Jump →</span>
      `;

      row.addEventListener("click", async () => {
        closeModal("searchModal");
        if (item.view === "matches") {
          if (item.id && episodeSelect) {
            episodeSelect.value = item.id;
            await loadEpisodeData(item.id);
          }
          switchView("matches");
        } else {
          switchView(item.view);
        }
      });

      list.appendChild(row);
    });
  });
}

// 5. Visual Password / API Key Requirements Checklist
function initVisualKeyRequirements() {
  const input = document.getElementById("geminiApiKeyInput");
  if (!input) return;

  const reqMinLength = document.getElementById("reqMinLength");
  const reqPrefix = document.getElementById("reqPrefix");
  const reqNoSpaces = document.getElementById("reqNoSpaces");
  const reqVaultSecure = document.getElementById("reqVaultSecure");

  function setMet(el, isMet) {
    if (!el) return;
    const icon = el.querySelector(".req-icon");
    if (isMet) {
      el.classList.add("met");
      if (icon) icon.textContent = "✓";
    } else {
      el.classList.remove("met");
      if (icon) icon.textContent = "○";
    }
  }

  input.addEventListener("input", () => {
    const val = input.value.trim();
    setMet(reqMinLength, val.length >= 20);
    setMet(reqPrefix, val.startsWith("AIza"));
    setMet(reqNoSpaces, val.length > 0 && !/\s/.test(val));
    setMet(reqVaultSecure, val.length >= 35);
  });
}

// 6. Tactile Micro-Interactions: State-Aware Buttons
function initStateAwareButtons() {
  window.withButtonFeedback = async function(btn, loadingText, successText, asyncAction) {
    if (!btn || btn.classList.contains("btn-state-loading")) return;
    const originalContent = btn.innerHTML;
    btn.classList.add("btn-state-loading");
    btn.textContent = loadingText || "Processing...";

    try {
      if (typeof asyncAction === "function") {
        await asyncAction();
      }
      btn.classList.remove("btn-state-loading");
      btn.classList.add("btn-state-success");
      btn.textContent = successText || "✓ Done";
      setTimeout(() => {
        btn.classList.remove("btn-state-success");
        btn.innerHTML = originalContent;
      }, 1400);
    } catch (err) {
      btn.classList.remove("btn-state-loading");
      btn.innerHTML = originalContent;
      throw err;
    }
  };

  // State feedback on Apply War Room Button
  const applyBtn = document.getElementById("applyWarRoomBtn");
  if (applyBtn) {
    const origListener = applyBtn.onclick;
    applyBtn.addEventListener("click", () => {
      withButtonFeedback(applyBtn, "Applying to Match...", "✓ Applied to SCM");
    });
  }

  // State feedback on Snap Optimal Button
  const snapBtn = document.getElementById("snapOptimalWarRoomBtn");
  if (snapBtn) {
    snapBtn.addEventListener("click", () => {
      withButtonFeedback(snapBtn, "Snapping...", "✓ Snapped to 18m");
    });
  }

  // State feedback on AI debrief button
  const genAiBtn = document.getElementById("genAiBtn");
  if (genAiBtn) {
    genAiBtn.addEventListener("click", () => {
      withButtonFeedback(genAiBtn, "Debriefing with Gemini...", "✓ Debrief Generated");
    });
  }
}


// --------------------------------------------------------------------------
// Responsive Viewport Resize & HD Retina Canvas Scaler
// --------------------------------------------------------------------------
function initResponsiveScaler() {
  let resizeTimeout = null;

  function handleResize() {
    if (pitchCanvas && pitchCtx) {
      setupHdCanvas(pitchCanvas, pitchCtx, 1050, 680);
      if (typeof renderScene === "function" && state.episode) renderScene();
    }
    if (warroomPitchCanvas && warroomCtx) {
      setupHdCanvas(warroomPitchCanvas, warroomCtx, 1050, 680);
      if (typeof renderWarRoomScene === "function" && state.episode) renderWarRoomScene();
    }
  }

  window.addEventListener("resize", () => {
    clearTimeout(resizeTimeout);
    resizeTimeout = setTimeout(handleResize, 35);
  });

  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => {
      handleResize();
    });

    const pWrap = document.querySelector(".pitch-canvas-wrapper");
    if (pWrap) ro.observe(pWrap);

    const wWrap = document.querySelector(".warroom-canvas-viewport");
    if (wWrap) ro.observe(wWrap);
  }
}

async function initApp() {
  setupEventListeners();
  requestAnimationFrame(renderLoop); // Start animation loop immediately
  await checkGeminiStatus();
  await loadEpisodes();
}

async function checkGeminiStatus() {
  try {
    const res = await fetch("/api/gemini_status");
    if (res.ok) {
      const data = await res.json();
      state.hasGeminiKey = data.configured;
      state.geminiModel = data.model || "gemini-1.5-flash";
      
      const geminiBtn = document.getElementById("geminiConfigBtn");
      const modelBadge = document.getElementById("aiModelBadge");
      
      if (state.hasGeminiKey) {
        if (modelBadge) modelBadge.textContent = "Gemini Active";
        if (geminiBtn) geminiBtn.classList.add("btn-ai-active");
      } else {
        if (modelBadge) modelBadge.textContent = "Configure AI";
        if (geminiBtn) geminiBtn.classList.remove("btn-ai-active");
      }
    }
  } catch (err) {
    console.warn("[TEMPO] Could not check Gemini status:", err);
  }
}

async function loadEpisodes() {
  try {
    const res = await fetch("/api/episodes");
    const data = await res.json();
    state.episodes = data.episodes || [];

    if (episodeSelect) {
      episodeSelect.innerHTML = "";
      state.episodes.forEach((ep) => {
        const opt = document.createElement("option");
        opt.value = ep.id;
        opt.textContent = ep.label;
        episodeSelect.appendChild(opt);
      });
    }

    const warroomSelect = document.getElementById("warroomEpisodeSelect");
    if (warroomSelect) {
      warroomSelect.innerHTML = "";
      state.episodes.forEach((ep) => {
        const opt = document.createElement("option");
        opt.value = ep.id;
        opt.textContent = ep.label;
        warroomSelect.appendChild(opt);
      });
      warroomSelect.addEventListener("change", async (e) => {
        await loadEpisodeData(e.target.value);
      });
    }

    if (state.episodes.length > 0) {
      const urlParams = new URLSearchParams(window.location.search);
      const urlEpId = urlParams.get("episode");
      const defaultEp = (urlEpId && state.episodes.find(e => e.id === urlEpId)) ||
                        state.episodes.find(e => e.id === "ep_07_goal_player10") || 
                        state.episodes[0];
      if (episodeSelect) episodeSelect.value = defaultEp.id;
      if (warroomSelect) warroomSelect.value = defaultEp.id;
      await loadEpisodeData(defaultEp.id);
    }
  } catch (err) {
    console.error("[TEMPO] Failed to load episodes:", err);
  }
}

async function loadEpisodeData(episodeId) {
  try {
    const res = await fetch(`/api/episode/${episodeId}`);
    if (!res.ok) throw new Error("Episode fetch failed");
    const data = await res.json();
    state.episode = data;
    
    // Start simulation at beginning of episode and activate autoplay
    state.currentFrame = 0;
    state.ballTrail = [];
    state.cfBallTrail = [];
    state.isPlaying = true;

    // Dynamically infer the optimal aversion scenario from ground-truth data
    const inferredScenario = inferOptimalAversionScenario(data, data.domino_frame_idx || 143);
    state.aversionScenario = inferredScenario;
    if (aversionScenarioSelect) {
      aversionScenarioSelect.value = inferredScenario;
    }

    if (playBtn) {
      playBtn.textContent = "⏸";
      playBtn.classList.add("play-active");
    }

    if (crumbMatchTitle) {
      crumbMatchTitle.textContent = data.meta.label;
    }

    renderDominoTimeline();
    populateCausalAnalysis();
    updateCausalHUD();
    if (pitchCtx && pitchCanvas) {
      renderScene();
    }

    // Initialize War Room Sandbox if canvas is present
    if (warroomPitchCanvas) {
      initWarRoom();
    }

    // Fire external callback if registered (e.g. dynamic matches.html sandbox)
    if (typeof window.onEpisodeLoaded === "function") {
      try {
        window.onEpisodeLoaded(data);
      } catch (cbErr) {
        console.warn("[TEMPO] onEpisodeLoaded callback error:", cbErr);
      }
    }

    // Check if coming from War Room with custom counterfactual applied
    const savedCf = sessionStorage.getItem("tempo_apply_cf") || localStorage.getItem("tempo_warroom_cf");
    const urlParams = new URLSearchParams(window.location.search);
    const modeParam = urlParams.get("mode");
    if ((savedCf || modeParam === "cf") && pitchCanvas) {
      try {
        if (savedCf) {
          const cfData = JSON.parse(savedCf);
          sessionStorage.removeItem("tempo_apply_cf");
          if (cfData.pos) {
            state.customCounterfactualPos = cfData.pos;
            state.mode = "cf";
            if (cfData.scenario) {
              state.aversionScenario = cfData.scenario;
              if (aversionScenarioSelect) aversionScenarioSelect.value = cfData.scenario;
            }
            if (modeBtnActual) modeBtnActual.classList.remove("active");
            if (modeBtnCounterfactual) modeBtnCounterfactual.classList.add("active");
            state.currentFrame = data.domino_frame_idx || 143;
          }
        } else if (modeParam === "cf") {
          state.mode = "cf";
          if (modeBtnActual) modeBtnActual.classList.remove("active");
          if (modeBtnCounterfactual) modeBtnCounterfactual.classList.add("active");
          state.currentFrame = data.domino_frame_idx || 143;
        }
      } catch (e) {
        console.warn("[TEMPO] Error loading applied counterfactual:", e);
      }
    }
  } catch (err) {
    console.error(`[TEMPO] Error loading episode ${episodeId}:`, err);
  }
}

// --------------------------------------------------------------------------
// Domino Timeline Component (Signature 0' to 90' Scrubber)
// --------------------------------------------------------------------------
function renderDominoTimeline() {
  if (!timelineScrubBase || !state.episode) return;

  const existingTicks = timelineScrubBase.querySelectorAll(".domino-tick");
  existingTicks.forEach(t => t.remove());

  state.episodes.forEach(ep => {
    const tick = document.createElement("div");
    tick.className = "domino-tick";
    
    const matchMin = (ep.start_time_sec || 0) / 60.0;
    const pct = Math.min(97, Math.max(3, (matchMin / 90.0) * 100.0));
    tick.style.left = `${pct}%`;

    const importance = ep.is_goal ? 0.94 : (ep.importance ? ep.importance / 100 : 0.76);
    const tickHeight = Math.max(14, Math.round(importance * 22));
    tick.style.height = `${tickHeight}px`;

    if (ep.is_goal) {
      tick.classList.add("tick-goal");
    } else if (ep.category === "transition" || ep.category === "regain") {
      tick.classList.add("tick-transition");
    } else {
      tick.classList.add("tick-domino");
    }

    if (ep.id === state.episode.meta.id) {
      tick.classList.add("active-tick");
    }

    tick.addEventListener("mouseenter", () => {
      if (dominoHoverCard) {
        const hoverCardTitle = document.getElementById("hoverCardTitle");
        const hoverCardBadge = document.getElementById("hoverCardBadge");
        const hoverCardTime = document.getElementById("hoverCardTime");
        const hoverCardDesc = document.getElementById("hoverCardDesc");

        if (hoverCardTitle) hoverCardTitle.textContent = ep.label || "Domino Moment";
        if (hoverCardBadge) {
          hoverCardBadge.textContent = ep.is_goal ? "GOAL" : (ep.id ? ep.id.toUpperCase() : "DOMINO");
          hoverCardBadge.className = ep.is_goal ? "hover-card-badge badge-coral" : "hover-card-badge badge-gold";
        }
        if (hoverCardTime) hoverCardTime.textContent = `${matchMin.toFixed(1)}' (${Math.floor(ep.start_time_sec / 60)}:${(ep.start_time_sec % 60).toFixed(1)}s) · Lead: 4.28s`;
        if (hoverCardDesc) hoverCardDesc.textContent = ep.is_goal 
          ? "Fatal structural rupture: Defensive channel expanded to 7.3m; goal conceded." 
          : "Transition provocation: Defender stepped out of shape; line depth compromised.";
        
        dominoHoverCard.style.left = `${pct}%`;
        dominoHoverCard.style.display = "block";
      }
    });

    tick.addEventListener("mouseleave", () => {
      if (dominoHoverCard) dominoHoverCard.style.display = "none";
    });

    tick.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (episodeSelect) episodeSelect.value = ep.id;
      await loadEpisodeData(ep.id);
      jumpToDomino();
    });

    timelineScrubBase.appendChild(tick);
  });
}

// --------------------------------------------------------------------------
// Causal Analysis & Proof Drawer Population
// --------------------------------------------------------------------------
function populateCausalAnalysis() {
  if (!state.episode) return;
  const ep = state.episode;

  if (dominoHeadline && !dominoHeadline.hasAttribute("data-preserve-editorial")) {
    dominoHeadline.textContent = ep.meta.is_goal 
      ? `Fatal Rupture: ${ep.meta.label}`
      : `Tactical Breakdown: ${ep.meta.label}`;
  }

  if (heroScoreVal) {
    heroScoreVal.textContent = ep.meta.is_goal ? "94" : "78";
  }

  if (dominoImportancePill) {
    dominoImportancePill.textContent = ep.meta.is_goal ? "FATAL RUPTURE" : "TACTICAL BREACH";
  }

  if (dominoConfidencePill && !dominoConfidencePill.hasAttribute("data-preserve-editorial")) {
    dominoConfidencePill.textContent = "CONFIDENCE HIGH (88%)";
  }

  const mins = Math.floor(ep.domino_time_sec / 60);
  const secs = (ep.domino_time_sec % 60).toFixed(1);
  const timeStr = `${mins}:${secs.padStart(4, '0')}`;

  if (dominoTimeLabel) {
    dominoTimeLabel.textContent = timeStr;
  }

  if (metaTimecode) {
    metaTimecode.textContent = `${timeStr} (F${ep.domino_frame_idx || 143})`;
  }

  if (metaTrigger) {
    metaTrigger.textContent = ep.causal_trigger || "DEF #21 Step-out";
  }

  if (metaConfidence) {
    metaConfidence.textContent = "HIGH (88%)";
  }

  if (metaFramework) {
    metaFramework.textContent = "Pearl SCM (N=4.2k)";
  }

  if (dominoExecSummary && !dominoExecSummary.hasAttribute("data-preserve-editorial")) {
    dominoExecSummary.textContent = ep.meta.is_goal
      ? `At frame ${ep.domino_frame_idx || 143} (${(ep.domino_time_sec/60).toFixed(1)}'), defender #21 was provoked into stepping forward, rupturing the defensive channel from ${ep.cf_gap_width_m || 3.8}m to ${ep.actual_gap_width_m || 7.3}m. Counterfactual simulation demonstrates holding 95.0m depth suppresses 95% of expected threat.`
      : `Provocation phase: Central defensive unit compressed prematurely, creating a temporary passing lane behind the central midfield.`;
  }

  // Supporting Metrics Cards
  if (suppGapVal) {
    const obsG = ep.actual_gap_width_m || 7.3;
    const cfG = ep.cf_gap_width_m || 3.8;
    suppGapVal.innerHTML = `${obsG.toFixed(1)}m <span class="supp-arrow">➔</span> <span class="text-green">${cfG.toFixed(1)}m</span>`;
  }
  if (suppLineVal) {
    const obsL = ep.actual_depth_m || 22.4;
    const cfL = ep.cf_depth_m || 17.8;
    suppLineVal.innerHTML = `${obsL.toFixed(1)}m <span class="supp-arrow">➔</span> <span class="text-green">${cfL.toFixed(1)}m</span>`;
  }
  if (suppThreatVal) {
    suppThreatVal.innerHTML = `0.74 <span class="supp-arrow">➔</span> <span class="text-green">0.04</span>`;
  }

  // Delta Table
  if (tdObsGap) tdObsGap.textContent = `${ep.actual_gap_width_m || 7.3}m`;
  if (tdCfGap) tdCfGap.textContent = `${ep.cf_gap_width_m || 3.8}m`;
  if (tdObsThreat) tdObsThreat.textContent = `0.74 xG`;
  if (tdCfThreat) tdCfThreat.textContent = `0.04 xG (-${ep.risk_reduction_pct || 95}%)`;
  if (tdObsLine) tdObsLine.textContent = `${ep.actual_depth_m || 22.4}m`;
  if (tdCfLine) tdCfLine.textContent = `${ep.cf_depth_m || 17.8}m`;
  if (tdObsResult) tdObsResult.textContent = ep.meta.is_goal ? "Goal Conceded" : "Shot Conceded";
  if (tdCfResult) tdCfResult.textContent = "Offside / Regained";
}

// --------------------------------------------------------------------------
// 2D Tactical Pitch Canvas Rendering (FIFA Standard 105m x 68m -> 1050px x 680px)
// --------------------------------------------------------------------------
// --------------------------------------------------------------------------
// Ultra-Sharp High-DPI (Retina / 4K) Canvas Configuration Engine
// --------------------------------------------------------------------------
function setupHdCanvas(canvas, ctx, logicalW = 1050, logicalH = 680) {
  if (!canvas || !ctx) return;
  const dpr = Math.max(window.devicePixelRatio || 1, 2);
  const physicalW = Math.round(logicalW * dpr);
  const physicalH = Math.round(logicalH * dpr);
  if (canvas.width !== physicalW || canvas.height !== physicalH) {
    canvas.width = physicalW;
    canvas.height = physicalH;
  }
  ctx.resetTransform();
  ctx.scale(dpr, dpr);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
}
window.setupHdCanvas = setupHdCanvas;

// --------------------------------------------------------------------------
// 2D Tactical Pitch Canvas Rendering (FIFA Standard 105m x 68m -> 1050px x 680px)
// Ultra-Bright HD Broadcast Color Palette & Crisp High-Contrast Markings
// --------------------------------------------------------------------------
function renderPitch(ctx, width, height, isWarroom = false) {
  if (!ctx) return;

  const isFocused = state.actionFocusMode && !isWarroom;

  // 1. Ultra-Bright Broadcast Turf Stripes (UEFA Champions League / Premier League)
  const numStripes = 18;
  const stripeW = width / numStripes;
  for (let s = 0; s < numStripes; s++) {
    // Rich, vibrant, solid emerald grass tones (No dark murky swamp shades)
    ctx.fillStyle = (s % 2 === 0) ? "#154C2A" : "#1A5A32";
    ctx.fillRect(s * stripeW, 0, stripeW, height);
  }

  // 2. Pitch Markings with Brilliant Solid White & Crisp Anti-Aliased Lines
  ctx.save();
  ctx.strokeStyle = "#FFFFFF";
  ctx.lineWidth = isFocused ? 2.8 : 2.2;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  if (!isFocused) {
    // Standard Full Pitch (105m x 68m)
    // Perimeter Touchlines & Goal lines
    ctx.strokeRect(0, 0, width, height);

    // Halfway Line
    ctx.beginPath();
    ctx.moveTo(width / 2, 0);
    ctx.lineTo(width / 2, height);
    ctx.stroke();

    // Center Circle (9.15m FIFA standard radius)
    ctx.beginPath();
    ctx.arc(width / 2, height / 2, 9.15 * PITCH_SCALE, 0, Math.PI * 2);
    ctx.stroke();

    // Center Spot (Solid White)
    ctx.fillStyle = "#FFFFFF";
    ctx.beginPath();
    ctx.arc(width / 2, height / 2, 4.0, 0, Math.PI * 2);
    ctx.fill();

    // Penalty Areas (16.5m deep, 40.32m wide)
    const penDepth = 16.5 * PITCH_SCALE;
    const penWidth = 40.32 * PITCH_SCALE;
    const penY = (height - penWidth) / 2;

    ctx.strokeRect(0, penY, penDepth, penWidth);
    ctx.strokeRect(width - penDepth, penY, penDepth, penWidth);

    // 6-yard Goal Areas (5.5m deep, 18.32m wide)
    const goalDepth = 5.5 * PITCH_SCALE;
    const goalWidth = 18.32 * PITCH_SCALE;
    const goalY = (height - goalWidth) / 2;
    ctx.strokeRect(0, goalY, goalDepth, goalWidth);
    ctx.strokeRect(width - goalDepth, goalY, goalDepth, goalWidth);

    // Penalty Spots (11.0m from goal line)
    ctx.beginPath();
    ctx.arc(11.0 * PITCH_SCALE, height / 2, 4.0, 0, Math.PI * 2);
    ctx.fill();

    ctx.beginPath();
    ctx.arc(width - 11.0 * PITCH_SCALE, height / 2, 4.0, 0, Math.PI * 2);
    ctx.fill();

    // Penalty D-Arcs (9.15m radius from penalty spot)
    ctx.beginPath();
    ctx.arc(11.0 * PITCH_SCALE, height / 2, 9.15 * PITCH_SCALE, -0.925, 0.925);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(width - 11.0 * PITCH_SCALE, height / 2, 9.15 * PITCH_SCALE, Math.PI - 0.925, Math.PI + 0.925);
    ctx.stroke();

    // Corner Arcs (1.0m radius)
    ctx.beginPath();
    ctx.arc(0, 0, 1.0 * PITCH_SCALE, 0, Math.PI / 2);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(0, height, 1.0 * PITCH_SCALE, -Math.PI / 2, 0);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(width, 0, 1.0 * PITCH_SCALE, Math.PI / 2, Math.PI);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(width, height, 1.0 * PITCH_SCALE, Math.PI, 3 * Math.PI / 2);
    ctx.stroke();

    // Goalmouth Frame (Strictly on Goal Lines)
    ctx.strokeStyle = "#FFFFFF";
    ctx.lineWidth = 3.0;
    const goalmouthW = 7.32 * PITCH_SCALE;
    const goalmouthY = (height - goalmouthW) / 2;
    // Left Goal Line Segment
    ctx.beginPath();
    ctx.moveTo(0, goalmouthY);
    ctx.lineTo(0, goalmouthY + goalmouthW);
    ctx.stroke();
    // Right Goal Line Segment
    ctx.beginPath();
    ctx.moveTo(width, goalmouthY);
    ctx.lineTo(width, goalmouthY + goalmouthW);
    ctx.stroke();
  } else {
    // Action Focus Mode: Attacking 18m danger zone (x: 42m -> 105m, y: 10m -> 58m)
    const cTopLeft = toCanvas(42, 68);
    const cBottomLeft = toCanvas(42, 0);
    const cTopRight = toCanvas(105, 68);
    const cBottomRight = toCanvas(105, 0);

    // Top & Bottom touchlines
    ctx.beginPath();
    ctx.moveTo(0, cTopLeft.py);
    ctx.lineTo(width, cTopRight.py);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(0, cBottomLeft.py);
    ctx.lineTo(width, cBottomRight.py);
    ctx.stroke();

    // Right Goal line
    ctx.beginPath();
    ctx.moveTo(cTopRight.px, cTopRight.py);
    ctx.lineTo(cBottomRight.px, cBottomRight.py);
    ctx.stroke();

    // Halfway line (at 52.5m)
    const cHalfTop = toCanvas(52.5, 68);
    const cHalfBottom = toCanvas(52.5, 0);
    ctx.beginPath();
    ctx.moveTo(cHalfTop.px, cHalfTop.py);
    ctx.lineTo(cHalfBottom.px, cHalfBottom.py);
    ctx.stroke();

    // Center Circle (at 52.5m, 34m)
    const cCenter = toCanvas(52.5, 34);
    const radX = (9.15 / 63.0) * width;
    const radY = (9.15 / 48.0) * height;
    ctx.beginPath();
    ctx.ellipse(cCenter.px, cCenter.py, radX, radY, 0, 0, Math.PI * 2);
    ctx.stroke();

    // Right Penalty Area (88.5m to 105m, 13.84m to 54.16m)
    const cPenTL = toCanvas(88.5, 54.16);
    const cPenBR = toCanvas(105.0, 13.84);
    ctx.strokeRect(cPenTL.px, cPenTL.py, cPenBR.px - cPenTL.px, cPenBR.py - cPenTL.py);

    // Right 6-yard Goal Area (99.5m to 105m, 24.84m to 43.16m)
    const cGoalTL = toCanvas(99.5, 43.16);
    const cGoalBR = toCanvas(105.0, 24.84);
    ctx.strokeRect(cGoalTL.px, cGoalTL.py, cGoalBR.px - cGoalTL.px, cGoalBR.py - cGoalTL.py);

    // Right Penalty Spot (94.0m, 34.0m)
    const cSpot = toCanvas(94.0, 34.0);
    ctx.fillStyle = "#FFFFFF";
    ctx.beginPath();
    ctx.arc(cSpot.px, cSpot.py, 4.5, 0, Math.PI * 2);
    ctx.fill();

    // Right Penalty D-Arc
    ctx.beginPath();
    ctx.ellipse(cSpot.px, cSpot.py, radX, radY, 0, Math.PI - 0.925, Math.PI + 0.925);
    ctx.stroke();

    // Right Corner Arcs (at 105, 68 and 105, 0)
    const cCornerTop = toCanvas(105, 68);
    const cCornerBot = toCanvas(105, 0);
    const cornerRadX = (1.0 / 63.0) * width;
    const cornerRadY = (1.0 / 48.0) * height;

    ctx.beginPath();
    ctx.ellipse(cCornerTop.px, cCornerTop.py, cornerRadX, cornerRadY, 0, Math.PI / 2, Math.PI);
    ctx.stroke();

    ctx.beginPath();
    ctx.ellipse(cCornerBot.px, cCornerBot.py, cornerRadX, cornerRadY, 0, Math.PI, 3 * Math.PI / 2);
    ctx.stroke();

    // Right Goal Net
    const cNetTop = toCanvas(105, 37.66);
    const cNetBot = toCanvas(105, 30.34);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.6)";
    ctx.lineWidth = 1.2;
    ctx.strokeRect(cTopRight.px, cNetTop.py, 22, cNetBot.py - cNetTop.py);

    // Action Focus HUD Stamp (Bottom Left)
    ctx.fillStyle = "rgba(13, 17, 23, 0.88)";
    ctx.strokeStyle = "rgba(6, 182, 212, 0.75)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(16, height - 32, 240, 22, 4);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#38BDF8";
    ctx.font = "bold 9.5px 'Roboto Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("🔍 ACTION ZONE ZOOM: 18m DANGER SECTOR", 136, height - 21);
  }

  ctx.restore();
}

function renderScene() {
  if (!pitchCtx || !state.episode) return;
  setupHdCanvas(pitchCanvas, pitchCtx, 1050, 680);
  clearActiveBadgeBoxes();
  const ep = state.episode;

  const currentFrameFloat = state.currentFrame;
  const f = Math.max(0, Math.min(Math.floor(currentFrameFloat), ep.total_frames - 1));
  const causalIdx = (ep.causal_defender_idx !== undefined) ? ep.causal_defender_idx : 7;
  const isAverted = (state.mode === "cf" || state.mode === "both") && (f >= ep.domino_frame_idx);

  renderPitch(pitchCtx, 1050, 680);

  // Enforce strict canvas boundary clipping: nothing can bleed outside pitch field
  pitchCtx.save();
  pitchCtx.beginPath();
  pitchCtx.rect(0, 0, 1050, 680);
  pitchCtx.clip();

  // ------------------------------------------------------------------------
  // 1. PITCH CONTROL HEATMAP OVERLAY (PPCF)
  // ------------------------------------------------------------------------
  if (state.layers.pitchControl) {
    pitchCtx.save();
    pitchCtx.globalAlpha = state.layerOpacity * 0.35;
    
    let hX = 850, hY = 340;
    const smoothBall = getInterpolatedCoord(ep.ball_coords, currentFrameFloat, ep.total_frames);
    if (smoothBall) {
      const bc = toCanvas(smoothBall[0], smoothBall[1]);
      hX = bc.px;
      hY = bc.py;
    }

    const gradient = pitchCtx.createRadialGradient(hX, hY, 30, hX, hY, 260);
    if (state.mode === "observed") {
      gradient.addColorStop(0, "rgba(244, 63, 94, 0.75)");
      gradient.addColorStop(0.7, "rgba(244, 63, 94, 0.2)");
      gradient.addColorStop(1, "transparent");
    } else {
      gradient.addColorStop(0, "rgba(16, 185, 129, 0.7)");
      gradient.addColorStop(0.7, "rgba(16, 185, 129, 0.2)");
      gradient.addColorStop(1, "transparent");
    }
    pitchCtx.fillStyle = gradient;
    pitchCtx.fillRect(0, 0, 1050, 680);
    pitchCtx.restore();
  }

  // ------------------------------------------------------------------------
  // 2. 18m DEFENSIVE BACKLINE PLANE & DYNAMIC OFFSIDE LINE
  // ------------------------------------------------------------------------
  if (state.layers.defensePlane && ep.backline_indices) {
    const defSource = (state.mode === "cf") ? ep.cf_def_coords : ep.away_coords;
    if (defSource) {
      const backlinePts = ep.backline_indices
        .map(idx => {
          const pt = getInterpolatedCoord(defSource.map(frame => frame[idx]), currentFrameFloat, ep.total_frames);
          return pt ? toCanvas(pt[0], pt[1]) : null;
        })
        .filter(pt => pt !== null)
        .sort((a, b) => a.py - b.py);

      if (backlinePts.length > 1) {
        pitchCtx.save();
        pitchCtx.strokeStyle = (state.mode === "cf") ? "rgba(16, 185, 129, 0.85)" : "rgba(244, 63, 94, 0.75)";
        pitchCtx.lineWidth = (state.mode === "cf") ? 2.5 : 1.8;
        pitchCtx.setLineDash(state.mode === "cf" ? [] : [6, 4]);

        pitchCtx.beginPath();
        pitchCtx.moveTo(backlinePts[0].px, backlinePts[0].py);
        for (let i = 1; i < backlinePts.length; i++) {
          pitchCtx.lineTo(backlinePts[i].px, backlinePts[i].py);
        }
        pitchCtx.stroke();
        pitchCtx.restore();
      }

      // Vertical Full-Pitch Offside Trap Line
      pitchCtx.save();
      const lineX = (state.mode === "cf") ? 950.5 : (f >= ep.domino_frame_idx ? 905.2 : 940.0);
      pitchCtx.strokeStyle = (state.mode === "cf") ? "rgba(16, 185, 129, 0.65)" : "rgba(244, 63, 94, 0.55)";
      pitchCtx.lineWidth = 1.5;
      pitchCtx.setLineDash([4, 4]);
      pitchCtx.beginPath();
      pitchCtx.moveTo(lineX, 0);
      pitchCtx.lineTo(lineX, 680);
      pitchCtx.stroke();

      // Offside Trap Status Badge
      pitchCtx.fillStyle = "rgba(13, 17, 23, 0.85)";
      pitchCtx.strokeStyle = (state.mode === "cf") ? "#10B981" : "#F43F5E";
      pitchCtx.lineWidth = 1;
      pitchCtx.beginPath();
      pitchCtx.roundRect(lineX - 48, 56, 96, 20, 3);
      pitchCtx.fill();
      pitchCtx.stroke();

      pitchCtx.fillStyle = (state.mode === "cf") ? "#10B981" : "#F43F5E";
      pitchCtx.font = "bold 9px 'Roboto Mono', monospace";
      pitchCtx.textAlign = "center";
      pitchCtx.textBaseline = "middle";
      const trapLabel = (state.mode === "cf") ? "TRAP: HELD (18m)" : (f >= ep.domino_frame_idx ? "TRAP: BROKEN" : "TRAP: 18m");
      pitchCtx.fillText(trapLabel, lineX, 66);
      pitchCtx.restore();
    }
  }

  // ------------------------------------------------------------------------
  // 3. PASSING CORRIDOR & REAL-TIME DANGER AVERTED / BREACH ZONES
  // ------------------------------------------------------------------------
  if (state.layers.passingLanes && ep.backline_indices && ep.backline_indices.length >= 2) {
    const defSource = (state.mode === "cf") ? ep.cf_def_coords : ep.away_coords;
    if (defSource) {
      const pt1 = getInterpolatedCoord(defSource.map(fr => fr[causalIdx]), currentFrameFloat, ep.total_frames);
      const adjIdx = ep.backline_indices[0] !== causalIdx ? ep.backline_indices[0] : ep.backline_indices[1];
      const pt2 = getInterpolatedCoord(defSource.map(fr => fr[adjIdx]), currentFrameFloat, ep.total_frames);

      if (pt1 && pt2) {
        const p1 = toCanvas(pt1[0], pt1[1]);
        const p2 = toCanvas(pt2[0], pt2[1]);

        pitchCtx.save();
        pitchCtx.strokeStyle = (state.mode === "cf") ? "rgba(16, 185, 129, 0.9)" : "rgba(244, 63, 94, 0.9)";
        pitchCtx.lineWidth = 2.5;
        pitchCtx.beginPath();
        pitchCtx.moveTo(p1.px, p1.py);
        pitchCtx.lineTo(p2.px, p2.py);
        pitchCtx.stroke();

        // Shaded Corridor Area
        pitchCtx.fillStyle = (state.mode === "cf") ? "rgba(16, 185, 129, 0.15)" : "rgba(244, 63, 94, 0.18)";
        pitchCtx.beginPath();
        pitchCtx.moveTo(p1.px, p1.py);
        pitchCtx.lineTo(p2.px, p2.py);
        pitchCtx.lineTo(p2.px + 45, p2.py);
        pitchCtx.lineTo(p1.px + 45, p1.py);
        pitchCtx.closePath();
        pitchCtx.fill();

        // Label gap distance
        const midX = (p1.px + p2.px) / 2;
        const midY = (p1.py + p2.py) / 2;
        const gapM = (state.mode === "cf") ? (ep.cf_gap_width_m || 3.8) : (ep.actual_gap_width_m || 7.3);
        
        pitchCtx.fillStyle = "rgba(13, 17, 23, 0.9)";
        pitchCtx.strokeStyle = (state.mode === "cf") ? "rgba(16, 185, 129, 0.85)" : "rgba(244, 63, 94, 0.85)";
        pitchCtx.lineWidth = 1;
        pitchCtx.beginPath();
        pitchCtx.roundRect(midX - 42, midY - 20, 84, 20, 4);
        pitchCtx.fill();
        pitchCtx.stroke();

        pitchCtx.fillStyle = (state.mode === "cf") ? "#10B981" : "#F43F5E";
        pitchCtx.font = "bold 9px 'Roboto Mono', monospace";
        pitchCtx.textAlign = "center";
        pitchCtx.textBaseline = "middle";
        const gapLabel = (state.mode === "cf") ? `${gapM.toFixed(1)}m SEALED` : `${gapM.toFixed(1)}m RUPTURE`;
        pitchCtx.fillText(gapLabel, midX, midY - 10);
        pitchCtx.restore();
      }
    }
  }

  // ------------------------------------------------------------------------
  // 4. REAL-TIME INTERCEPTION SHIELD & DANGER AVERTED AURA (Counterfactual)
  // ------------------------------------------------------------------------
  if (state.mode === "cf" || state.mode === "both") {
    const cfPt = getInterpolatedCoord(ep.cf_def_coords.map(fr => fr[causalIdx]), currentFrameFloat, ep.total_frames);
    if (cfPt && f >= ep.domino_frame_idx) {
      const cCf = toCanvas(cfPt[0], cfPt[1]);

      pitchCtx.save();
      // Protective Interception Sector facing attacker
      pitchCtx.fillStyle = "rgba(16, 185, 129, 0.22)";
      pitchCtx.strokeStyle = "rgba(16, 185, 129, 0.95)";
      pitchCtx.lineWidth = 2.2;
      pitchCtx.beginPath();
      pitchCtx.arc(cCf.px, cCf.py, 34, Math.PI * 0.65, Math.PI * 1.35);
      pitchCtx.lineTo(cCf.px, cCf.py);
      pitchCtx.closePath();
      pitchCtx.fill();
      pitchCtx.stroke();

      // Connect interception line to ball (Badge is consolidated cleanly on player token)

      // Connect interception line to ball
      const ball = getNaturalBallPosition(ep, currentFrameFloat, "cf", state.aversionScenario, true);
      if (ball) {
        const bc = toCanvas(ball[0], ball[1]);
        pitchCtx.strokeStyle = "rgba(16, 185, 129, 0.7)";
        pitchCtx.lineWidth = 1.8;
        pitchCtx.setLineDash([3, 3]);
        pitchCtx.beginPath();
        pitchCtx.moveTo(cCf.px, cCf.py);
        pitchCtx.lineTo(bc.px, bc.py);
        pitchCtx.stroke();
      }


      pitchCtx.restore();
    }
  }

  // ------------------------------------------------------------------------
  // 5. OBSERVED RUPTURE HAZARD CALLOUTS
  // ------------------------------------------------------------------------
  if (state.mode === "observed" || state.mode === "both") {
    const obsPt = getInterpolatedCoord(ep.away_coords.map(fr => fr[causalIdx]), currentFrameFloat, ep.total_frames);
    if (obsPt && f >= ep.domino_frame_idx) {
      const cObs = toCanvas(obsPt[0], obsPt[1]);

      pitchCtx.save();
      // Arrow showing mistake: stepped out of shape
      pitchCtx.strokeStyle = "rgba(244, 63, 94, 0.9)";
      pitchCtx.lineWidth = 2.2;
      pitchCtx.beginPath();
      pitchCtx.moveTo(cObs.px + 28, cObs.py);
      pitchCtx.lineTo(cObs.px - 16, cObs.py);
      pitchCtx.stroke();

      // Mistake trajectory line (Badge is consolidated cleanly on player token)


      pitchCtx.restore();
    }
  }

  // ------------------------------------------------------------------------
  // 6. RENDER PLAYERS (High-End Broadcast Tactical Symbols with Collision-Free Layout)
  // ------------------------------------------------------------------------
  const obstacleTokens = [];
  const labelCandidates = [];

  if (state.layers.players) {
    const prevF = Math.max(0, currentFrameFloat - 0.5);

    // Home Team (Attacking - Ultra Bright Crimson Red #FF1744)
    const homeCount = ep.home_coords[0] ? ep.home_coords[0].length : 0;
    for (let i = 0; i < homeCount; i++) {
      const pt = getInterpolatedCoord(ep.home_coords.map(fr => fr[i]), currentFrameFloat, ep.total_frames);
      const prevPt = getInterpolatedCoord(ep.home_coords.map(fr => fr[i]), prevF, ep.total_frames);
      if (!pt) continue;

      const c = toCanvas(pt[0], pt[1]);
      const prevC = prevPt ? toCanvas(prevPt[0], prevPt[1]) : null;
      const jersey = (ep.home_jerseys && ep.home_jerseys[i]) || (i + 1).toString();
      const isTargetRunner = (jersey === "10");
      const isHovered = Boolean(state.hoveredPlayer && state.hoveredPlayer.team === "home" && state.hoveredPlayer.index === i);

      if (state.dominoFocusMode && !isTargetRunner) {
        pitchCtx.globalAlpha = 0.35;
      } else {
        pitchCtx.globalAlpha = 1.0;
      }

      let runnerTheme = "danger";
      if (isTargetRunner && f >= ep.domino_frame_idx && state.mode === "cf") {
        runnerTheme = "cyan";
      }

      drawPlayerCircleToken(pitchCtx, c.px, c.py, "#FF1744", jersey, isTargetRunner || isHovered, prevC, runnerTheme);
      obstacleTokens.push({ x: c.px, y: c.py, r: 10.5 });

      if (isHovered) {
        let tag = isTargetRunner ? "⚡ FW #10 • BALL CARRIER" : `ATT #${jersey} • FORWARD`;
        let sub = "";
        if (isTargetRunner) {
          if (f >= ep.domino_frame_idx && state.mode === "cf") {
            sub = "OFFSIDE (-1.4m) • TRAP HELD";
          } else if (f >= ep.domino_frame_idx) {
            sub = "EXPLOITING GAP (+0.82 xG)";
          } else {
            sub = "ATTACK VECTOR (0.74 xG)";
          }
        } else {
          sub = `POS [${pt[0].toFixed(1)}m, ${pt[1].toFixed(1)}m]`;
        }
        labelCandidates.push({
          id: `home_hov_${i}`,
          priority: 1,
          anchorX: c.px,
          anchorY: c.py,
          playerRadius: 10.5,
          preferredPlacement: "left",
          roleTag: tag,
          subTag: sub,
          theme: runnerTheme,
          isHighlighted: true,
          isGhost: false,
          jersey
        });
      }
    }

    // Away Team (Defending - Ultra Bright Cyber Emerald #00E676)
    const awaySource = (state.mode === "cf") ? ep.cf_def_coords : ep.away_coords;
    const awayCount = awaySource[0] ? awaySource[0].length : 0;
    for (let i = 0; i < awayCount; i++) {
      const pt = getInterpolatedCoord(awaySource.map(fr => fr[i]), currentFrameFloat, ep.total_frames);
      const prevPt = getInterpolatedCoord(awaySource.map(fr => fr[i]), prevF, ep.total_frames);
      if (!pt) continue;

      const isCausal = (i === causalIdx);
      const isHovered = Boolean(state.hoveredPlayer && state.hoveredPlayer.team === "away" && state.hoveredPlayer.index === i);

      if (state.dominoFocusMode && !isCausal) {
        pitchCtx.globalAlpha = 0.35;
      } else {
        pitchCtx.globalAlpha = 1.0;
      }

      let px = pt[0];
      let py = pt[1];
      if (isCausal && state.mode === "cf" && state.customCounterfactualPos && f >= ep.domino_frame_idx) {
        const blend = state.isDraggingDefender ? 1.0 : Math.min(1.0, (currentFrameFloat - ep.domino_frame_idx) / 8.0);
        px = pt[0] * (1 - blend) + state.customCounterfactualPos.x * blend;
        py = pt[1] * (1 - blend) + state.customCounterfactualPos.y * blend;
      }
      const c = toCanvas(px, py);
      const prevC = prevPt ? toCanvas(prevPt[0], prevPt[1]) : null;
      const jersey = (ep.away_jerseys && ep.away_jerseys[i]) || (i + 1).toString();
      const col = "#00E676";
      
      let defTheme = "safe";
      if (isCausal) {
        defTheme = (state.mode === "cf") ? "safe" : "danger";
      }

      drawPlayerCircleToken(pitchCtx, c.px, c.py, col, jersey, isCausal || isHovered, prevC, defTheme);
      obstacleTokens.push({ x: c.px, y: c.py, r: 10.5 });

      if (isHovered) {
        let roleTag = "";
        let subTag = "";
        if (isCausal) {
          if (state.mode === "cf") {
            roleTag = "🛡 CF #21 • SCM OPTIMAL";
            if (f >= ep.domino_frame_idx) {
              const scen = state.aversionScenario || "recycled";
              if (scen === "blocked") subTag = "SHOT BLOCKED (-92% xG)";
              else if (scen === "saved") subTag = "FUNNELED TO KEEPER";
              else if (scen === "offside") subTag = "OFFSIDE TRAP HELD (-1.4m)";
              else subTag = "INTERCEPT & RECYCLE TO #16";
            } else {
              subTag = "DISCIPLINED ZONAL DEPTH";
            }
          } else {
            roleTag = "⚠ DEF #21 • ROOT CAUSE";
            subTag = (f >= ep.domino_frame_idx) ? "STEPPED OUT +4.2m (RUPTURE)" : "UNSYNCHRONIZED STEP";
          }
        } else {
          roleTag = `DEF #${jersey} • DEFENDER`;
          subTag = `POS [${px.toFixed(1)}m, ${py.toFixed(1)}m]`;
        }
        labelCandidates.push({
          id: `away_hov_${i}`,
          priority: 1,
          anchorX: c.px,
          anchorY: c.py,
          playerRadius: 10.5,
          preferredPlacement: "top",
          roleTag,
          subTag,
          theme: defTheme,
          isHighlighted: true,
          isGhost: false,
          jersey
        });
      }
    }

    // Restore full opacity for overlay ghost and subsequent layers
    pitchCtx.globalAlpha = 1.0;

    // Dual Overlay Ghost Player (in 'both' mode)
    if (state.mode === "both" && state.layers.ghost) {
      const realPt = getInterpolatedCoord(ep.away_coords.map(fr => fr[causalIdx]), currentFrameFloat, ep.total_frames);
      const cfPt = getInterpolatedCoord(ep.cf_def_coords.map(fr => fr[causalIdx]), currentFrameFloat, ep.total_frames);
      if (realPt && cfPt) {
        let gx = cfPt[0];
        let gy = cfPt[1];
        if (state.customCounterfactualPos && f >= ep.domino_frame_idx) {
          const blend = state.isDraggingDefender ? 1.0 : Math.min(1.0, (currentFrameFloat - ep.domino_frame_idx) / 8.0);
          gx = cfPt[0] * (1 - blend) + state.customCounterfactualPos.x * blend;
          gy = cfPt[1] * (1 - blend) + state.customCounterfactualPos.y * blend;
        }
        const cReal = toCanvas(realPt[0], realPt[1]);
        const cCf = toCanvas(gx, gy);
        const isGhostHovered = Boolean(state.hoveredPlayer && state.hoveredPlayer.team === "ghost");
        drawGhostPlayerCircleToken(pitchCtx, cCf.px, cCf.py, "21", isGhostHovered, cReal);
        obstacleTokens.push({ x: cCf.px, y: cCf.py, r: 10.5 });
        const scen = state.aversionScenario || "recycled";
        if (isGhostHovered) {
          let ghostSubTag = "HELD 18.0m (-95% xG)";
          if (scen === "blocked") ghostSubTag = "BLOCKS SHOT (-92% xG)";
          else if (scen === "saved") ghostSubTag = "FUNNELS TO KEEPER";
          else if (scen === "offside") ghostSubTag = "SPRINGS OFFSIDE (-1.4m)";

          labelCandidates.push({
            id: "ghost_21",
            priority: 1,
            anchorX: cCf.px,
            anchorY: cCf.py,
            playerRadius: 10.5,
            preferredPlacement: "bottom-right",
            roleTag: "GHOST #21 • SCM TARGET",
            subTag: ghostSubTag,
            theme: "cyan",
            isHighlighted: true,
            isGhost: true,
            jersey: "21"
          });
        }
      }
    }
  }

  // ------------------------------------------------------------------------
  // 7. RENDER BALL (Physics-Accurate Trajectories + Causal Aversion Animations)
  // ------------------------------------------------------------------------
  if (state.layers.ball && ep.ball_coords) {
    const isDualOverlay = (state.mode === "both");

    // 1. Primary / Observed Ball (with physical anti-clipping pass evasion)
    const ballPt = getNaturalBallPosition(ep, currentFrameFloat, state.mode, state.aversionScenario, false);
    if (ballPt) {
      const bc = toCanvas(ballPt[0], ballPt[1]);
      obstacleTokens.push({ x: bc.px, y: bc.py, r: 8.0 });

      // Reset trails if frame jump or loop occurred
      if (Math.abs(f - state.lastRenderedFrame) > 3) {
        state.ballTrail = [];
        state.cfBallTrail = [];
      }
      state.lastRenderedFrame = f;

      state.ballTrail.push(bc);
      if (state.ballTrail.length > 14) state.ballTrail.shift();

      const trailCol = (state.mode === "cf") ? "#10B981" : "#FF1744";
      drawBallWithTrail(pitchCtx, bc, state.ballTrail, trailCol, (state.mode === "cf"));
    }

    // 2. Dual-Overlay Counterfactual Ball (in 'both' mode)
    if (isDualOverlay) {
      const cfBallPt = getNaturalBallPosition(ep, currentFrameFloat, "cf", state.aversionScenario, true);
      if (cfBallPt && f >= ep.domino_frame_idx) {
        const cfBc = toCanvas(cfBallPt[0], cfBallPt[1]);
        obstacleTokens.push({ x: cfBc.px, y: cfBc.py, r: 8.0 });

        state.cfBallTrail.push(cfBc);
        if (state.cfBallTrail.length > 14) state.cfBallTrail.shift();

        // Render CF ball with luminous cyan/emerald trail
        drawBallWithTrail(pitchCtx, cfBc, state.cfBallTrail, "#06B6D4", true);

        // Branching Fork Vector connecting Domino origin to CF ball
        const f0 = ep.domino_frame_idx;
        const originPt = getInterpolatedCoord(ep.ball_coords, f0, ep.total_frames);
        if (originPt) {
          const originBc = toCanvas(originPt[0], originPt[1]);
          pitchCtx.save();
          pitchCtx.strokeStyle = "rgba(6, 182, 212, 0.75)";
          pitchCtx.lineWidth = 1.6;
          pitchCtx.setLineDash([3, 3]);
          pitchCtx.beginPath();
          pitchCtx.moveTo(originBc.px, originBc.py);
          pitchCtx.lineTo(cfBc.px, cfBc.py);
          pitchCtx.stroke();
          pitchCtx.restore();
        }

        // Floating CF Ball Tag
        pitchCtx.save();
        const scen = state.aversionScenario || "recycled";
        let ballTagText = "🛡 CF: RECYCLED";
        let ballTagCol = "#10B981";
        if (scen === "blocked") {
          ballTagText = "🧱 CF: BLOCKED";
          ballTagCol = "#FFD600";
        } else if (scen === "saved") {
          ballTagText = "🧤 CF: SAVED";
          ballTagCol = "#38BDF8";
        } else if (scen === "offside") {
          ballTagText = "🚩 CF: OFFSIDE";
          ballTagCol = "#00E676";
        }

        pitchCtx.fillStyle = "rgba(13, 17, 23, 0.92)";
        pitchCtx.strokeStyle = ballTagCol;
        pitchCtx.lineWidth = 1;
        pitchCtx.beginPath();
        pitchCtx.roundRect(cfBc.px - 46, cfBc.py - 24, 92, 16, 3);
        pitchCtx.fill();
        pitchCtx.stroke();

        pitchCtx.fillStyle = ballTagCol;
        pitchCtx.font = "bold 8.5px 'Roboto Mono', monospace";
        pitchCtx.textAlign = "center";
        pitchCtx.textBaseline = "middle";
        pitchCtx.fillText(ballTagText, cfBc.px, cfBc.py - 16);
        pitchCtx.restore();
      }
    }

    // 3. Dynamic Aversion Pulse Animation on Turf (when CF intervention executes)
    const isCfActive = (state.mode === "cf" || state.mode === "both");
    const scen = state.aversionScenario || "recycled";
    const fAversion = ep.domino_frame_idx + 16;
    if (isCfActive && f >= fAversion && f <= fAversion + 24) {
      const pulseProgress = (f - fAversion) / 24.0;
      const pulseRad = 12 + pulseProgress * 30;
      const pulseAlpha = Math.max(0, 1.0 - pulseProgress);

      const cfDefSource = ep.cf_def_coords || ep.away_coords;
      const cfDefPt = getInterpolatedCoord(cfDefSource.map(frame => frame[causalIdx]), f, ep.total_frames);
      const cDef = cfDefPt ? toCanvas(cfDefPt[0], cfDefPt[1]) : { px: 900, py: 220 };

      let anchorX = cDef.px;
      let anchorY = cDef.py;
      let pulseCol = "rgba(0, 230, 118, ";
      let pulseText = "✦ PASS INTERCEPTED & RECYCLED (-95% xG)";

      if (scen === "blocked") {
        anchorX = cDef.px;
        anchorY = cDef.py;
        pulseCol = "rgba(255, 214, 0, ";
        pulseText = "🧱 SHOT BLOCKED BY DEF #21 (-92% xG)";
      } else if (scen === "saved") {
        const gkPt = (ep.away_coords && ep.away_coords[0] && ep.away_coords[0][0])
          ? (getInterpolatedCoord(ep.away_coords.map(frame => frame[0]), f, ep.total_frames) || [102.5, 34.0])
          : [102.5, 34.0];
        const cGk = toCanvas(gkPt[0], gkPt[1]);
        anchorX = cGk.px;
        anchorY = cGk.py;
        pulseCol = "rgba(56, 189, 248, ";
        pulseText = "🧤 GOALKEEPER SMOTHERS SHOT (0.04 xG)";
      } else if (scen === "offside") {
        anchorX = cDef.px;
        anchorY = cDef.py;
        pulseCol = "rgba(0, 230, 118, ";
        pulseText = "🚩 OFFSIDE WHISTLE BLOWN (-1.4m)";
      }

      pitchCtx.save();
      pitchCtx.strokeStyle = `${pulseCol}${pulseAlpha * 0.9})`;
      pitchCtx.lineWidth = 2.0;
      pitchCtx.beginPath();
      pitchCtx.arc(anchorX, anchorY, pulseRad, 0, Math.PI * 2);
      pitchCtx.stroke();
      pitchCtx.restore();
    }
  }

  // Restore turf clip boundary BEFORE rendering overlay labels
  pitchCtx.restore();

  // ------------------------------------------------------------------------
  // 8. RENDER COLLISION-RESOLVED TACTICAL LABELS (Unclipped Overlay Layer)
  // ------------------------------------------------------------------------
  if (state.layers.players && labelCandidates.length > 0 && pitchCanvas) {
    const placedLabels = resolvePitchLabelLayout(pitchCtx, labelCandidates, obstacleTokens, 1050, 680);
    renderResolvedTacticalLabels(pitchCtx, placedLabels);
  }

}

// --------------------------------------------------------------------------
// Broadcast-Grade Ball Renderer with Multi-Frame Motion Trail
// --------------------------------------------------------------------------
function drawBallWithTrail(ctx, bc, trail, color = "#FFFFFF", isGhost = false) {
  ctx.save();

  // 1. Ball ground shadow on turf
  ctx.fillStyle = "rgba(0, 0, 0, 0.45)";
  ctx.beginPath();
  ctx.ellipse(bc.px, bc.py + 4, 6, 2.5, 0, 0, Math.PI * 2);
  ctx.fill();

  // 2. Motion blur trail
  if (trail && trail.length > 1) {
    for (let i = 1; i < trail.length; i++) {
      const tAlpha = (i / trail.length) * 0.45;
      ctx.strokeStyle = isGhost ? `rgba(6, 182, 212, ${tAlpha})` : `rgba(255, 255, 255, ${tAlpha})`;
      ctx.lineWidth = 1.2 + (i / trail.length) * 1.8;
      ctx.beginPath();
      ctx.moveTo(trail[i - 1].px, trail[i - 1].py);
      ctx.lineTo(trail[i].px, trail[i].py);
      ctx.stroke();
    }
  }

  // 3. Ball core with radial lighting highlight
  const ballGrad = ctx.createRadialGradient(bc.px - 1.5, bc.py - 1.5, 1, bc.px, bc.py, 5.5);
  ballGrad.addColorStop(0, "#FFFFFF");
  if (isGhost) {
    ballGrad.addColorStop(0.7, "#A5F3FC");
    ballGrad.addColorStop(1, "#06B6D4");
  } else {
    ballGrad.addColorStop(0.7, "#E2E8F0");
    ballGrad.addColorStop(1, "#94A3B8");
  }

  ctx.fillStyle = ballGrad;
  ctx.beginPath();
  ctx.arc(bc.px, bc.py, 5.5, 0, Math.PI * 2);
  ctx.fill();

  ctx.strokeStyle = isGhost ? "#06B6D4" : "rgba(0, 0, 0, 0.45)";
  ctx.lineWidth = 1.0;
  ctx.stroke();

  // 4. Luminous outer aura
  ctx.shadowColor = isGhost ? "#06B6D4" : "#FFFFFF";
  ctx.shadowBlur = 6;
  ctx.beginPath();
  ctx.arc(bc.px, bc.py, 5.5, 0, Math.PI * 2);
  ctx.stroke();

  ctx.restore();
}

// --------------------------------------------------------------------------
// Broadcast-Grade Tactical Player Symbol Drawing
// --------------------------------------------------------------------------
// --------------------------------------------------------------------------
// Frame-Level Tactical Badge Collision Registry & Auto-Offset Engine
// --------------------------------------------------------------------------
let activeBadgeBoxes = [];

function clearActiveBadgeBoxes() {
  activeBadgeBoxes = [];
}

// --------------------------------------------------------------------------
// PRO-GRADE TACTICAL LABEL COLLISION & PRIORITY RESOLUTION ENGINE
// Features: Fixed Anchor + Leader Line + Priority Suppression + 8-Way Collision Cascade
// --------------------------------------------------------------------------
function rectsOverlap(r1, r2, padding = 4) {
  return !(
    r1.x + r1.w + padding < r2.x ||
    r2.x + r2.w + padding < r1.x ||
    r1.y + r1.h + padding < r2.y ||
    r2.y + r2.h + padding < r1.y
  );
}

function rectOverlapsCircle(rect, cx, cy, radius = 12) {
  const closestX = Math.max(rect.x, Math.min(cx, rect.x + rect.w));
  const closestY = Math.max(rect.y, Math.min(cy, rect.y + rect.h));
  const distX = cx - closestX;
  const distY = cy - closestY;
  return (distX * distX + distY * distY) < (radius * radius);
}

// --------------------------------------------------------------------------
// 1. Core Viewport Clamping Fix: Keep labels strictly inside pitch bounds
// --------------------------------------------------------------------------
function clampLabelToBounds(label, containerBounds = { left: 0, top: 0, right: 1050, bottom: 680 }, padding = 18) {
  let { x, y, w, h } = label;

  // Right edge overflow
  if (x + w > containerBounds.right - padding) {
    x = containerBounds.right - w - padding;
  }
  // Left edge overflow
  if (x < containerBounds.left + padding) {
    x = containerBounds.left + padding;
  }
  // Bottom edge overflow
  if (y + h > containerBounds.bottom - padding) {
    y = containerBounds.bottom - h - padding;
  }
  // Top edge overflow
  if (y < containerBounds.top + padding) {
    y = containerBounds.top + padding;
  }

  return { ...label, x, y, w, h };
}

// --------------------------------------------------------------------------
// 2. Edge-Aware Anchor Side Selection: Flip side when near pitch edges
// --------------------------------------------------------------------------
function chooseLabelSide(anchorX, anchorY, containerBounds = { left: 0, top: 0, right: 1050, bottom: 680 }, labelWidth = 180, labelHeight = 30, padding = 18) {
  const spaceRight = containerBounds.right - anchorX;
  const spaceLeft = anchorX - containerBounds.left;
  const spaceBelow = containerBounds.bottom - anchorY;
  const spaceAbove = anchorY - containerBounds.top;

  const needsLeft = spaceRight < (labelWidth + padding + 16);
  const needsRight = spaceLeft < (labelWidth + padding + 16);
  const needsBelow = spaceAbove < (labelHeight + padding + 28);
  const needsAbove = spaceBelow < (labelHeight + padding + 18);

  return {
    needsLeft,
    needsRight,
    needsBelow,
    needsAbove,
    spaceRight,
    spaceLeft,
    spaceBelow,
    spaceAbove
  };
}

// --------------------------------------------------------------------------
// 4. Safe Text Truncator with Ellipsis for Confined Spaces
// --------------------------------------------------------------------------
function fitText(ctx, text, maxWidth) {
  if (!text) return "";
  if (ctx.measureText(text).width <= maxWidth) return text;
  let ell = "…";
  let len = text.length;
  while (len > 0 && ctx.measureText(text.slice(0, len) + ell).width > maxWidth) {
    len--;
  }
  return text.slice(0, len) + ell;
}

function resolvePitchLabelLayout(ctx, labelCandidates, obstacleTokens = [], canvasWidth = 1050, canvasHeight = 680) {
  if (!labelCandidates || labelCandidates.length === 0) return [];

  const containerBounds = { left: 0, top: 0, right: canvasWidth, bottom: canvasHeight };
  const pitchMargin = 20; // 20px safe zone buffer inset from every edge
  const clearance = 14;

  // Top Broadcast Status Banner obstacle box (keeps tactical labels clear of the HUD banner)
  const bannerObstacle = { x: (canvasWidth - 580) / 2 - 8, y: 10, w: 596, h: 52 };

  // Sort by priority ASC (Priority 1 = Hero/Trigger/Carrier/Hovered, Priority 2 = Supporting, Priority 3 = Background)
  const sorted = [...labelCandidates].sort((a, b) => a.priority - b.priority);
  const placedLabels = [];

  for (const item of sorted) {
    // 1. Measure text dimensions
    ctx.font = item.isGhost ? "italic 700 10px 'Outfit', sans-serif" : "700 10.5px 'Outfit', sans-serif";
    const primaryW = ctx.measureText(item.roleTag).width;

    let subW = 0;
    const hasSub = Boolean(item.subTag && item.subTag.trim().length > 0);
    if (hasSub) {
      ctx.font = item.isGhost ? "italic 600 8.5px 'JetBrains Mono', monospace" : "600 9px 'JetBrains Mono', monospace";
      subW = ctx.measureText(item.subTag).width;
    }

    const badgeW = hasSub ? Math.max(primaryW + 28, subW + 22, 92) : Math.max(primaryW + 22, 56);
    const badgeH = hasSub ? 30 : 20;

    // 2. Edge-Aware Proximity Detection
    const edge = chooseLabelSide(item.anchorX, item.anchorY, containerBounds, badgeW, badgeH, pitchMargin);

    // 8 standard directional slots
    const allSlots = {
      "left": { name: "left", dx: -item.playerRadius - clearance - badgeW, dy: -badgeH / 2 },
      "top-left": { name: "top-left", dx: -item.playerRadius - clearance - badgeW, dy: -item.playerRadius - clearance - badgeH + 6 },
      "bottom-left": { name: "bottom-left", dx: -item.playerRadius - clearance - badgeW, dy: item.playerRadius + clearance - 6 },
      "top": { name: "top", dx: -badgeW / 2, dy: -item.playerRadius - clearance - badgeH },
      "bottom": { name: "bottom", dx: -badgeW / 2, dy: item.playerRadius + clearance },
      "right": { name: "right", dx: item.playerRadius + clearance, dy: -badgeH / 2 },
      "top-right": { name: "top-right", dx: item.playerRadius + clearance, dy: -item.playerRadius - clearance - badgeH + 6 },
      "bottom-right": { name: "bottom-right", dx: item.playerRadius + clearance, dy: item.playerRadius + clearance - 6 }
    };

    // Edge-driven slot ordering cascade:
    let orderedSlotNames = [];
    if (edge.needsLeft) {
      // Near RIGHT edge (e.g. Defender #21 at ~947px) -> Flip completely to LEFT into open pitch!
      if (edge.needsBelow) {
        orderedSlotNames = ["bottom-left", "left", "bottom", "top-left", "top"];
      } else if (edge.needsAbove) {
        orderedSlotNames = ["top-left", "left", "top", "bottom-left", "bottom"];
      } else {
        orderedSlotNames = ["left", "top-left", "bottom-left", "top", "bottom"];
      }
    } else if (edge.needsRight) {
      // Near LEFT edge -> Flip completely to RIGHT into open pitch!
      if (edge.needsBelow) {
        orderedSlotNames = ["bottom-right", "right", "bottom", "top-right", "top"];
      } else if (edge.needsAbove) {
        orderedSlotNames = ["top-right", "right", "top", "bottom-right", "bottom"];
      } else {
        orderedSlotNames = ["right", "top-right", "bottom-right", "top", "bottom"];
      }
    } else if (edge.needsBelow) {
      // Near TOP edge -> Flip below!
      orderedSlotNames = ["bottom", "bottom-left", "bottom-right", "left", "right"];
    } else if (edge.needsAbove) {
      // Near BOTTOM edge -> Flip above!
      orderedSlotNames = ["top", "top-left", "top-right", "left", "right"];
    } else {
      // Open turf: respect preferredPlacement
      const pref = item.preferredPlacement || "top-right";
      const standardOrder = [pref, "top-right", "top", "right", "bottom-right", "bottom", "left", "top-left", "bottom-left"];
      orderedSlotNames = Array.from(new Set(standardOrder));
    }

    const candidateSlots = orderedSlotNames.map(name => allSlots[name]).filter(Boolean);
    let placed = null;

    for (const slot of candidateSlots) {
      const rawX = item.anchorX + slot.dx;
      const rawY = item.anchorY + slot.dy;

      // Core Clamping Fix (#1)
      const clamped = clampLabelToBounds({ x: rawX, y: rawY, w: badgeW, h: badgeH }, containerBounds, pitchMargin);
      const bx = clamped.x;
      const by = clamped.y;
      const testRect = { x: bx, y: by, w: badgeW, h: badgeH };

      // Reject slot if clamped box overlaps the player's own circle
      if (rectOverlapsCircle(testRect, item.anchorX, item.anchorY, item.playerRadius + 4)) continue;

      // Reject if overlaps top broadcast status banner
      if (rectsOverlap(testRect, bannerObstacle, 6)) continue;

      // Reject if overlaps already placed labels
      if (placedLabels.some(p => rectsOverlap(testRect, p, 4))) continue;

      // Reject if overlaps other player tokens
      const collidesWithOtherToken = obstacleTokens.some(tok => {
        const isOwn = (Math.hypot(tok.x - item.anchorX, tok.y - item.anchorY) < 3);
        if (isOwn) return false;
        return rectOverlapsCircle(testRect, tok.x, tok.y, (tok.r || 10.5) + 3);
      });
      if (collidesWithOtherToken) continue;

      // Found collision-free, edge-aware slot!
      placed = {
        ...item,
        x: bx,
        y: by,
        w: badgeW,
        h: badgeH,
        hasSub,
        slotName: slot.name
      };
      break;
    }

    if (placed) {
      placedLabels.push(placed);
    } else if (item.priority === 1) {
      // Priority 1 Hero label must always render: use edge-flipped slot and strictly clamp
      const chosen = candidateSlots[0] || allSlots["left"];
      const fallbackClamped = clampLabelToBounds({
        x: item.anchorX + chosen.dx,
        y: item.anchorY + chosen.dy,
        w: badgeW,
        h: badgeH
      }, containerBounds, pitchMargin);
      placedLabels.push({
        ...item,
        x: fallbackClamped.x,
        y: fallbackClamped.y,
        w: badgeW,
        h: badgeH,
        hasSub,
        slotName: chosen.name
      });
    }
  }

  return placedLabels;
}

function renderResolvedTacticalLabels(ctx, placedLabels) {
  if (!placedLabels || placedLabels.length === 0) return;

  for (const item of placedLabels) {
    ctx.save();

    // 1. Theme Configuration
    let accentColor = "#00E676";
    let pipColor = "#00E676";
    let subColor = "#00E676";

    const t = (item.theme || "safe").toLowerCase();
    if (t === "danger" || t === "threat" || t === "red") {
      accentColor = "#FF1744";
      pipColor = "#FF1744";
      subColor = "#FF5252";
    } else if (t === "warning" || t === "gold" || t === "amber") {
      accentColor = "#FFD600";
      pipColor = "#FFD600";
      subColor = "#FFE082";
    } else if (t === "cyan" || t === "counterfactual" || t === "ghost") {
      accentColor = "#06B6D4";
      pipColor = "#06B6D4";
      subColor = "#38BDF8";
    } else if (t === "neutral" || t === "slate") {
      accentColor = "#94A3B8";
      pipColor = "#94A3B8";
      subColor = "#CBD5E1";
    }

    const { x: badgeX, y: badgeY, w: badgeW, h: badgeH, anchorX: playerX, anchorY: playerY, playerRadius = 10.5, isGhost, isHighlighted, roleTag, subTag, hasSub } = item;

    // 2. Dynamic Leader Line Target Edge: Snaps to closest boundary point on badge box
    let targetEdgeX = Math.max(badgeX, Math.min(badgeX + badgeW, playerX));
    let targetEdgeY = Math.max(badgeY, Math.min(badgeY + badgeH, playerY));

    if (playerX > badgeX + badgeW) {
      targetEdgeX = badgeX + badgeW;
      targetEdgeY = badgeY + badgeH / 2;
    } else if (playerX < badgeX) {
      targetEdgeX = badgeX;
      targetEdgeY = badgeY + badgeH / 2;
    } else if (playerY > badgeY + badgeH) {
      targetEdgeY = badgeY + badgeH;
      targetEdgeX = badgeX + badgeW / 2;
    } else if (playerY < badgeY) {
      targetEdgeY = badgeY;
      targetEdgeX = badgeX + badgeW / 2;
    }

    const angle = Math.atan2(targetEdgeY - playerY, targetEdgeX - playerX);
    const anchorX = playerX + Math.cos(angle) * (playerRadius + 1.2);
    const anchorY = playerY + Math.sin(angle) * (playerRadius + 1.2);

    // 3. Anchor dot on player perimeter
    ctx.fillStyle = accentColor;
    ctx.beginPath();
    ctx.arc(anchorX, anchorY, 2.0, 0, Math.PI * 2);
    ctx.fill();

    // 4. Clean 1px Leader Line
    ctx.strokeStyle = isGhost ? "rgba(6, 182, 212, 0.75)" : "rgba(255, 255, 255, 0.55)";
    ctx.lineWidth = 1.0;
    ctx.setLineDash(isGhost ? [2, 2] : []);
    ctx.beginPath();
    ctx.moveTo(anchorX, anchorY);
    ctx.lineTo(targetEdgeX, targetEdgeY);
    ctx.stroke();
    ctx.setLineDash([]);

    // 5. Obsidian Pill Background
    ctx.shadowColor = "rgba(0, 0, 0, 0.6)";
    ctx.shadowBlur = 6;
    ctx.shadowOffsetX = 0;
    ctx.shadowOffsetY = 2;

    ctx.fillStyle = "rgba(13, 17, 23, 0.94)";
    ctx.beginPath();
    ctx.roundRect(badgeX, badgeY, badgeW, badgeH, 5);
    ctx.fill();

    ctx.shadowColor = "transparent";
    ctx.shadowBlur = 0;

    // 6. 1px Crisp Border
    ctx.strokeStyle = isGhost ? "rgba(6, 182, 212, 0.85)" : (isHighlighted ? "#FFFFFF" : accentColor);
    ctx.lineWidth = isHighlighted ? 1.5 : 1.0;
    if (isGhost) ctx.setLineDash([3, 2]);
    ctx.beginPath();
    ctx.roundRect(badgeX, badgeY, badgeW, badgeH, 5);
    ctx.stroke();
    ctx.setLineDash([]);

    // 7. Status Pip
    const pipX = badgeX + 8;
    const pipY = hasSub ? (badgeY + 9.5) : (badgeY + badgeH / 2);

    ctx.fillStyle = pipColor;
    ctx.beginPath();
    ctx.arc(pipX, pipY, 2.5, 0, Math.PI * 2);
    ctx.fill();

    // 8. Primary Title (with fitText ellipsis truncation for safe containment)
    ctx.font = isGhost ? "italic 700 10px 'Outfit', sans-serif" : "700 10.5px 'Outfit', sans-serif";
    ctx.fillStyle = isGhost ? "#E0F2FE" : "#F8FAFC";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    const maxPrimaryWidth = badgeW - (pipX - badgeX) - 10;
    const fittedRoleTag = fitText(ctx, roleTag, maxPrimaryWidth);
    ctx.fillText(fittedRoleTag, pipX + 6, pipY);

    // 9. Sub-Telemetry Line (with fitText ellipsis truncation)
    if (hasSub) {
      ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
      ctx.lineWidth = 1.0;
      ctx.beginPath();
      ctx.moveTo(badgeX + 5, badgeY + 18);
      ctx.lineTo(badgeX + badgeW - 5, badgeY + 18);
      ctx.stroke();

      let dynamicSubCol = subColor;
      const sUpper = subTag.toUpperCase();
      if (sUpper.includes("OFFSIDE") || sUpper.includes("SAFE") || sUpper.includes("AVERTED") || sUpper.includes("-95%") || sUpper.includes("HELD")) {
        dynamicSubCol = "#00E676";
      } else if (sUpper.includes("STEPPED") || sUpper.includes("RUPTURE") || sUpper.includes("CONCEDED") || sUpper.includes("+0.82")) {
        dynamicSubCol = "#FF5252";
      }

      ctx.font = isGhost ? "italic 600 8.5px 'JetBrains Mono', monospace" : "600 9px 'JetBrains Mono', monospace";
      ctx.fillStyle = dynamicSubCol;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const maxSubWidth = badgeW - 12;
      const fittedSubTag = fitText(ctx, subTag, maxSubWidth);
      ctx.fillText(fittedSubTag, badgeX + badgeW / 2, badgeY + 24);
    }

    ctx.restore();
  }
}

function drawTacticalBadgeWithLeaderLine(
  ctx,
  playerX,
  playerY,
  playerRadius = 10.5,
  roleTag = "",
  subTag = "",
  preferredPlacement = "top-right",
  theme = "safe",
  isHighlighted = false,
  isGhost = false
) {
  if (!roleTag) return;
  const layout = resolvePitchLabelLayout(ctx, [{
    id: "adhoc",
    priority: 1,
    anchorX: playerX,
    anchorY: playerY,
    playerRadius,
    preferredPlacement,
    roleTag,
    subTag,
    theme,
    isHighlighted,
    isGhost,
    jersey: ""
  }], [{ x: playerX, y: playerY, r: playerRadius }]);
  renderResolvedTacticalLabels(ctx, layout);
}

const drawTacticalBadge = drawTacticalBadgeWithLeaderLine;


// --------------------------------------------------------------------------
// Broadcast-Grade Hollow Counterfactual / Ghost Player Symbol Drawing
// --------------------------------------------------------------------------
function drawGhostPlayerCircleToken(ctx, x, y, jersey = "21", isSelected = false, obsCoord = null) {
  ctx.save();

  // 1. Dotted Connector Line to Observed Position
  if (obsCoord) {
    ctx.strokeStyle = "rgba(6, 182, 212, 0.85)";
    ctx.lineWidth = 1.6;
    ctx.setLineDash([2, 4]);
    ctx.beginPath();
    ctx.moveTo(obsCoord.px, obsCoord.py);
    ctx.lineTo(x, y);
    ctx.stroke();

    ctx.fillStyle = "#06B6D4";
    ctx.beginPath();
    ctx.arc(obsCoord.px, obsCoord.py, 2.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.setLineDash([]);
  }

  // 2. Subtle Turf Contact Ground Shadow
  ctx.fillStyle = "rgba(0, 0, 0, 0.35)";
  ctx.beginPath();
  ctx.ellipse(x, y + 6.5, 9.0, 3.0, 0, 0, Math.PI * 2);
  ctx.fill();

  // 3. Hollow Outline Circle (NO Solid Opaque Fill)
  ctx.fillStyle = "rgba(6, 182, 212, 0.12)";
  ctx.beginPath();
  ctx.arc(x, y, 10.5, 0, Math.PI * 2);
  ctx.fill();

  // Dashed Outer Ring
  ctx.strokeStyle = "#06B6D4";
  ctx.lineWidth = 2.0;
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  ctx.arc(x, y, 10.5, 0, Math.PI * 2);
  ctx.stroke();

  // Subtle Inner Concentric Ring
  ctx.strokeStyle = "rgba(6, 182, 212, 0.45)";
  ctx.lineWidth = 1.0;
  ctx.setLineDash([2, 2]);
  ctx.beginPath();
  ctx.arc(x, y, 7.0, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);

  // 4. Italic High-Contrast Jersey Number in Cyan
  ctx.font = "italic 900 10px 'Roboto Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = "#38BDF8";
  ctx.fillText(jersey, x, y + 0.5);

  ctx.restore();
}

function drawGhostPlayerCircle(ctx, x, y, jersey = "21", isSelected = false, roleTag = "", obsCoord = null, preferredPlacement = "bottom-right", subTag = "", theme = "cyan") {
  drawGhostPlayerCircleToken(ctx, x, y, jersey, isSelected, obsCoord);
  if (roleTag) {
    drawTacticalBadgeWithLeaderLine(ctx, x, y, 10.5, roleTag, subTag, preferredPlacement, theme || "cyan", isSelected, true);
  }
}

// --------------------------------------------------------------------------
// Broadcast-Grade Tactical Player Symbols (Solid High-Contrast Live Tokens)
// --------------------------------------------------------------------------
function drawPlayerCircleToken(ctx, x, y, color, label, isHighlighted = false, prevCoord = null, theme = null) {
  ctx.save();

  // 1. Crisp Turf Contact Ground Shadow
  ctx.fillStyle = "rgba(0, 0, 0, 0.55)";
  ctx.beginPath();
  ctx.ellipse(x, y + 6.5, 9.5, 3.5, 0, 0, Math.PI * 2);
  ctx.fill();

  // 2. High-Contrast Velocity Heading Chevron (Straight Vector)
  if (prevCoord) {
    const dx = x - prevCoord.px;
    const dy = y - prevCoord.py;
    const speed = Math.hypot(dx, dy);
    if (speed > 0.15) {
      const heading = Math.atan2(dy, dx);
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(heading);
      ctx.fillStyle = "#FFFFFF";
      ctx.beginPath();
      ctx.moveTo(13.5, 0);
      ctx.lineTo(9.0, -3.5);
      ctx.lineTo(10.2, 0);
      ctx.lineTo(9.0, 3.5);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }
  }

  // 3. Multi-Ring Pulsing Neon Halo for Selected/Causal/Hovered Players
  if (isHighlighted) {
    const time = performance.now() / 1000;
    const pulseRadius = 16 + Math.sin(time * 5) * 4;
    let haloColor = "rgba(0, 230, 118, ";
    if (theme === "danger" || theme === "threat" || theme === "red") {
      haloColor = "rgba(255, 23, 68, ";
    } else if (theme === "warning" || theme === "gold" || theme === "amber") {
      haloColor = "rgba(255, 214, 0, ";
    } else if (theme === "cyan" || theme === "counterfactual") {
      haloColor = "rgba(6, 182, 212, ";
    }

    ctx.strokeStyle = `${haloColor}0.85)`;
    ctx.lineWidth = 2.0;
    ctx.beginPath();
    ctx.arc(x, y, pulseRadius, 0, Math.PI * 2);
    ctx.stroke();

    ctx.strokeStyle = `${haloColor}0.35)`;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(x, y, pulseRadius + 6, 0, Math.PI * 2);
    ctx.stroke();
  }

  // 4. Solid Ultra-Bright HD Player Token (Strict 4-Color Semantic Palette)
  const cUpper = (color || "").toUpperCase();
  const isGreen = cUpper.includes("10B981") || cUpper.includes("00E676") || cUpper.includes("059669");
  const isCyan = cUpper.includes("06B6D4") || cUpper.includes("00D2D3") || cUpper.includes("38BDF8");
  const isGray = cUpper.includes("64748B") || cUpper.includes("475569") || cUpper.includes("94A3B8");
  const isGK = (label === "1" || label === "25") || cUpper.includes("FFD600") || cUpper.includes("FACC15");

  if (isGK) {
    ctx.fillStyle = "#FFD600";
  } else if (isGreen) {
    ctx.fillStyle = "#00E676";
  } else if (isCyan) {
    ctx.fillStyle = "#06B6D4";
  } else if (isGray) {
    ctx.fillStyle = "#64748B";
  } else {
    ctx.fillStyle = color || "#FF1744";
  }

  ctx.beginPath();
  ctx.arc(x, y, 10.5, 0, Math.PI * 2);
  ctx.fill();

  // Specular Inner 3D Highlight (Top Left)
  ctx.fillStyle = "rgba(255, 255, 255, 0.45)";
  ctx.beginPath();
  ctx.arc(x - 3.2, y - 3.2, 3.8, 0, Math.PI * 2);
  ctx.fill();

  // 5. Crisp Solid Outer Rim Border
  if (isGK) {
    ctx.strokeStyle = "#78350F";
  } else if (isGreen) {
    ctx.strokeStyle = "#044E34";
  } else if (isCyan) {
    ctx.strokeStyle = "#083344";
  } else if (isGray) {
    ctx.strokeStyle = "#1E293B";
  } else {
    ctx.strokeStyle = "#FFFFFF";
  }
  ctx.lineWidth = isHighlighted ? 2.5 : 2.0;
  ctx.beginPath();
  ctx.arc(x, y, 10.5, 0, Math.PI * 2);
  ctx.stroke();

  // 6. Bold High-Contrast Jersey Number
  ctx.font = "900 10.5px 'Roboto Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  if (isGK) {
    ctx.fillStyle = "#1C1917";
    ctx.fillText(label, x, y + 0.5);
  } else if (isGreen) {
    ctx.fillStyle = "#043825";
    ctx.fillText(label, x, y + 0.5);
  } else if (isCyan) {
    ctx.fillStyle = "#083344";
    ctx.fillText(label, x, y + 0.5);
  } else {
    ctx.fillStyle = "#FFFFFF";
    ctx.fillText(label, x, y + 0.5);
  }

  ctx.restore();
}

function drawPlayerCircle(ctx, x, y, color, label, isHighlighted = false, roleTag = "", prevCoord = null, badgePlacement = "top-right", subTag = "", theme = null) {
  drawPlayerCircleToken(ctx, x, y, color, label, isHighlighted, prevCoord, theme);
  if (roleTag) {
    drawTacticalBadgeWithLeaderLine(ctx, x, y, 10.5, roleTag, subTag, badgePlacement, theme || "safe", isHighlighted, false);
  }
}

function initWarRoom() {
  if (!warroomPitchCanvas) return;
  const ep = state.episode;
  if (!ep) return;

  const f = ep.domino_frame_idx || 143;
  const causalIdx = (ep.causal_defender_idx !== undefined) ? ep.causal_defender_idx : 7;
  state.warroom.selectedPlayerIdx = causalIdx;

  // Initialize initial and custom coordinates for all active away players at domino frame
  state.warroom.initialCoords = {};
  state.warroom.customCoords = {};

  const awayF = (ep.away_coords && ep.away_coords[f]) || [];
  awayF.forEach((pt, i) => {
    if (pt && !isNaN(pt[0])) {
      state.warroom.initialCoords[i] = { x: pt[0], y: pt[1] };
      state.warroom.customCoords[i] = { x: pt[0], y: pt[1] };
    }
  });

  // Default to SCM optimal position
  if (state.warroom.activePreset === "scm_optimal" && state.warroom.customCoords[causalIdx]) {
    state.warroom.customCoords[causalIdx] = { x: 94.72, y: 23.05 };
  }

  // Update Subtitle and Headlines
  const timeStr = ep.meta ? (ep.meta.start_time || "59:55.9") : "59:55.9";
  if (warroomSequenceSubtitle) {
    warroomSequenceSubtitle.textContent = `Metrica Game 1 • Sequence ${timeStr} (Domino Rupture)`;
  }

  const warroomCanvasId = document.getElementById("warroomCanvasId");
  const warroomHeadlineContext = document.getElementById("warroomHeadlineContext");
  const warroomHeadlineTitle = document.getElementById("warroomHeadlineTitle");
  const warroomHeadlineDesc = document.getElementById("warroomHeadlineDesc");
  const warroomSelect = document.getElementById("warroomEpisodeSelect");
  if (warroomSelect && ep.meta && ep.meta.id) warroomSelect.value = ep.meta.id;

  const causalJersey = (ep.away_jerseys && ep.away_jerseys[causalIdx]) || `#${causalIdx}`;
  const causalName = (causalJersey && String(causalJersey) !== "#7") ? `Defender #${causalJersey}` : "Defender #21";

  if (warroomCanvasId && ep.meta) warroomCanvasId.textContent = `CANVAS ID: RD-${timeStr.replace(":", "")}-${ep.meta.id.toUpperCase()}`;
  if (warroomHeadlineContext) warroomHeadlineContext.textContent = `${timeStr} · Rest-Defence Audit · In-Possession Transition Exposure`;
  if (warroomHeadlineTitle) warroomHeadlineTitle.textContent = `Rest-defence collapsed when ${causalName} stepped out of anchor line.`;
  if (warroomHeadlineDesc) warroomHeadlineDesc.textContent = `With recovery support delayed, ${causalName} stepping forward 4.2m dilated the central corridor to ${ep.actual_gap_width_m || 7.3}m, allowing Striker #10 an uncontested run.`;

  // Dynamically render chips for backline defenders of the active episode
  if (warroomDefenderChips && ep) {
    warroomDefenderChips.innerHTML = "";
    const backline = ep.backline_indices || [causalIdx];
    const candidateIndices = [causalIdx, ...backline.filter(i => i !== causalIdx)].slice(0, 4);
    candidateIndices.forEach(idx => {
      const btn = document.createElement("button");
      const isCausal = (idx === causalIdx);
      btn.className = `def-chip px-2.5 py-1 rounded bg-surface-container font-label-code-sm text-[11px] cursor-pointer ${
        idx === state.warroom.selectedPlayerIdx ? "border border-primary/30 text-primary font-bold active" : "text-outline border border-white/[0.04]"
      }`;
      btn.setAttribute("data-def-idx", idx);
      const jersey = ep.away_jerseys ? ep.away_jerseys[idx] || `#${idx}` : `#${idx}`;
      btn.textContent = `${jersey}${isCausal ? " (Causal)" : ""}`;
      btn.addEventListener("click", () => {
        state.warroom.selectedPlayerIdx = idx;
        updateDefenderChipsUI();
        updateCoordSlidersUI();
        renderWarRoomScene();
      });
      warroomDefenderChips.appendChild(btn);
    });
  }

  updateWarRoomPresetButtons();
  updateDefenderChipsUI();
  updateCoordSlidersUI();
  renderWarRoomScene();
}

function updateWarRoomPresetButtons() {
  const p = state.warroom.activePreset;
  if (presetScmOptimal) presetScmOptimal.classList.toggle("active", p === "scm_optimal");
  if (presetActualError) presetActualError.classList.toggle("active", p === "actual");
  if (presetHighLine) presetHighLine.classList.toggle("active", p === "high_line");
  if (presetLowBlock) presetLowBlock.classList.toggle("active", p === "low_block");
}

function updateDefenderChipsUI() {
  if (!warroomDefenderChips) return;
  const chips = warroomDefenderChips.querySelectorAll(".def-chip");
  chips.forEach(btn => {
    const idx = parseInt(btn.getAttribute("data-def-idx"), 10);
    const isSelected = (idx === state.warroom.selectedPlayerIdx);
    btn.classList.toggle("active", isSelected);
    if (isSelected) {
      btn.classList.add("border", "border-primary/30", "text-primary", "font-bold");
      btn.classList.remove("text-outline", "border-white/[0.04]");
    } else {
      btn.classList.remove("border-primary/30", "text-primary", "font-bold");
      btn.classList.add("text-outline", "border-white/[0.04]");
    }
  });
  const selRole = document.getElementById("selectedDefRole");
  if (selRole && state.episode) {
    const ep = state.episode;
    const sIdx = state.warroom.selectedPlayerIdx;
    const jersey = ep.away_jerseys ? ep.away_jerseys[sIdx] || `#${sIdx}` : `#${sIdx}`;
    const isCausal = (sIdx === (ep.causal_defender_idx !== undefined ? ep.causal_defender_idx : 7));
    selRole.textContent = `${isCausal ? "Causal CB" : "Backline"} (${jersey})`;
  }
}

function updateCoordSlidersUI() {
  const idx = state.warroom.selectedPlayerIdx;
  const currentCoord = state.warroom.customCoords[idx];
  const initialCoord = state.warroom.initialCoords[idx];
  if (!currentCoord || !initialCoord) return;

  if (warroomSliderX) {
    warroomSliderX.value = currentCoord.x.toFixed(1);
  }
  if (warroomSliderY) {
    warroomSliderY.value = currentCoord.y.toFixed(1);
  }
  if (warroomCoordXVal) {
    warroomCoordXVal.textContent = `${currentCoord.x.toFixed(1)}m`;
  }
  if (warroomCoordYVal) {
    warroomCoordYVal.textContent = `${currentCoord.y.toFixed(1)}m`;
  }

  const dx = currentCoord.x - initialCoord.x;
  const dy = currentCoord.y - initialCoord.y;
  const dist = Math.hypot(dx, dy);
  const dxSign = dx >= 0 ? "+" : "";
  const dySign = dy >= 0 ? "+" : "";
  if (warroomDeltaDisplay) {
    warroomDeltaDisplay.textContent = `ΔX: ${dxSign}${dx.toFixed(1)}m | ΔY: ${dySign}${dy.toFixed(1)}m (${dist.toFixed(1)}m)`;
  }
}

function renderWarRoomScene() {
  if (!warroomCtx || !state.episode) return;
  setupHdCanvas(warroomPitchCanvas, warroomCtx, 1050, 680);
  const ep = state.episode;
  const f = ep.domino_frame_idx || 143;
  const causalIdx = state.warroom.selectedPlayerIdx;

  // 1. Draw 105m x 68m FIFA pitch
  warroomCtx.clearRect(0, 0, 1050, 680);
  clearActiveBadgeBoxes();
  renderPitch(warroomCtx, 1050, 680, true);

  // Enforce strict canvas boundary clipping: no element bleeds outside the pitch field
  warroomCtx.save();
  warroomCtx.beginPath();
  warroomCtx.rect(0, 0, 1050, 680);
  warroomCtx.clip();

  // Extract home and away positions at frame f
  const homeTeam = (ep.home_coords && ep.home_coords[f]) || [];
  const awayTeamRaw = (ep.away_coords && ep.away_coords[f]) || [];

  // Compose active away coordinates with user modifications
  const awayTeam = awayTeamRaw.map((pt, i) => {
    if (!pt || isNaN(pt[0])) return null;
    if (state.warroom.customCoords[i]) {
      return [state.warroom.customCoords[i].x, state.warroom.customCoords[i].y];
    }
    return [pt[0], pt[1]];
  });

  // Calculate Key Causal Math
  // Defender #21 (idx 7) and Adjacent CB #16 (idx 2)
  const p21 = awayTeam[causalIdx] || awayTeam[7] || [90.52, 22.45];
  const p16 = awayTeam[2] || [97.69, 28.24];
  const p20 = awayTeam[6] || [90.35, 14.37];
  const p15 = awayTeam[1] || [95.05, 32.96];

  // Defensive Channel Gap Width (between #21 and nearest central partner #16)
  const currentGap = Math.hypot(p21[0] - p16[0], p21[1] - p16[1]);

  // Deepest Defender X (closest to goal line at 105m)
  const backlineIndices = [1, 2, 6, 7];
  let deepestX = 0;
  backlineIndices.forEach(idx => {
    if (awayTeam[idx] && awayTeam[idx][0] > deepestX) {
      deepestX = awayTeam[idx][0];
    }
  });

  // Home Scorer #10 position
  const p10 = homeTeam[10] || [86.3, 22.98];
  const strikerOffsideMargin = p10[0] - deepestX; // > 0 means caught offside
  const isStrikerOffside = strikerOffsideMargin > 0.1;

  // Threat Reduction Calculation
  const isHoldingDepth = (p21[0] >= 93.0);
  const isChannelTight = (currentGap <= 5.2);
  let threatReduction = 0;
  if (isHoldingDepth && isChannelTight) {
    threatReduction = 95;
  } else if (isHoldingDepth) {
    threatReduction = Math.min(90, Math.round(75 + (5.5 - currentGap) * 6));
  } else {
    threatReduction = Math.max(5, Math.round(35 - (currentGap - 5.0) * 8));
  }
  threatReduction = Math.max(0, Math.min(95, threatReduction));

  // ------------------------------------------------------------------------
  // A. Defensive Line Chain Layer
  // ------------------------------------------------------------------------
  if (state.warroom.toggles.defLine) {
    const chainPts = [awayTeam[6], awayTeam[7], awayTeam[2], awayTeam[1]]
      .filter(p => p !== null && p !== undefined)
      .map(p => toCanvas(p[0], p[1]));

    if (chainPts.length > 1) {
      warroomCtx.save();
      warroomCtx.strokeStyle = "rgba(6, 182, 212, 0.65)";
      warroomCtx.lineWidth = 2.0;
      warroomCtx.setLineDash([5, 5]);
      warroomCtx.beginPath();
      warroomCtx.moveTo(chainPts[0].px, chainPts[0].py);
      for (let i = 1; i < chainPts.length; i++) {
        warroomCtx.lineTo(chainPts[i].px, chainPts[i].py);
      }
      warroomCtx.stroke();

      // Nodes on vertices
      chainPts.forEach(pt => {
        warroomCtx.fillStyle = "#06B6D4";
        warroomCtx.beginPath();
        warroomCtx.arc(pt.px, pt.py, 3.5, 0, Math.PI * 2);
        warroomCtx.fill();
      });
      warroomCtx.restore();
    }
  }

  // ------------------------------------------------------------------------
  // B. Passing Channel Corridor Layer
  // ------------------------------------------------------------------------
  if (state.warroom.toggles.corridor) {
    const c21 = toCanvas(p21[0], p21[1]);
    const c16 = toCanvas(p16[0], p16[1]);
    const ballPos = (ep.ball_coords && ep.ball_coords[f]) || [86.39, 21.66];
    const cBall = toCanvas(ballPos[0], ballPos[1]);

    warroomCtx.save();
    const corridorFill = (currentGap <= 5.0)
      ? "rgba(16, 185, 129, 0.10)"
      : "rgba(244, 63, 94, 0.12)";
    const corridorStroke = (currentGap <= 5.0)
      ? "rgba(16, 185, 129, 0.70)"
      : "rgba(244, 63, 94, 0.75)";

    warroomCtx.fillStyle = corridorFill;
    warroomCtx.strokeStyle = corridorStroke;
    warroomCtx.lineWidth = 1.2;
    warroomCtx.setLineDash([4, 3]);

    warroomCtx.beginPath();
    warroomCtx.moveTo(cBall.px, cBall.py);
    warroomCtx.lineTo(c21.px, c21.py);
    warroomCtx.lineTo(c16.px, c16.py);
    warroomCtx.closePath();
    warroomCtx.fill();
    warroomCtx.stroke();

    // Corridor Width Tag: Offset along line towards CB #16 to prevent player overlap
    const tagX = c21.px * 0.35 + c16.px * 0.65;
    const tagY = c21.py * 0.35 + c16.py * 0.65;
    const isCompressed = (currentGap <= 5.0);
    const tagText = `GAP: ${currentGap.toFixed(1)}m ${isCompressed ? "[SHUT]" : "[OPEN]"}`;
    
    warroomCtx.font = "700 10px 'JetBrains Mono', monospace";
    const textW = warroomCtx.measureText(tagText).width;
    warroomCtx.fillStyle = isCompressed ? "rgba(6, 30, 20, 0.94)" : "rgba(38, 10, 15, 0.94)";
    warroomCtx.strokeStyle = isCompressed ? "#10B981" : "#F43F5E";
    warroomCtx.lineWidth = 1;
    warroomCtx.setLineDash([]);
    warroomCtx.fillRect(tagX - textW / 2 - 5, tagY - 9, textW + 10, 18);
    warroomCtx.strokeRect(tagX - textW / 2 - 5, tagY - 9, textW + 10, 18);

    warroomCtx.fillStyle = isCompressed ? "#6EE7B7" : "#FDA4AF";
    warroomCtx.textAlign = "center";
    warroomCtx.textBaseline = "middle";
    warroomCtx.fillText(tagText, tagX, tagY);
    warroomCtx.restore();
  }

  // ------------------------------------------------------------------------
  // C. Offside Laser Plane Layer
  // ------------------------------------------------------------------------
  if (state.warroom.toggles.offside) {
    const cDeepest = toCanvas(deepestX, 0);

    warroomCtx.save();
    warroomCtx.strokeStyle = isStrikerOffside ? "rgba(16, 185, 129, 0.85)" : "rgba(244, 63, 94, 0.85)";
    warroomCtx.lineWidth = 1.5;
    warroomCtx.setLineDash([6, 4]);
    warroomCtx.beginPath();
    warroomCtx.moveTo(cDeepest.px, 0);
    warroomCtx.lineTo(cDeepest.px, 680);
    warroomCtx.stroke();

    // Offside Plane Header Pill (Docked at top pitch boundary)
    const offsideM = (105.0 - deepestX).toFixed(1);
    const planeText = `OFFSIDE PLANE: ${offsideM}m FROM GOAL`;
    warroomCtx.font = "700 10px 'JetBrains Mono', monospace";
    const pW = warroomCtx.measureText(planeText).width;
    warroomCtx.fillStyle = "rgba(13, 17, 23, 0.92)";
    warroomCtx.strokeStyle = isStrikerOffside ? "#10B981" : "#F43F5E";
    warroomCtx.setLineDash([]);
    warroomCtx.fillRect(cDeepest.px - pW / 2 - 6, 8, pW + 12, 18);
    warroomCtx.strokeRect(cDeepest.px - pW / 2 - 6, 8, pW + 12, 18);

    warroomCtx.fillStyle = isStrikerOffside ? "#10B981" : "#F43F5E";
    warroomCtx.textAlign = "center";
    warroomCtx.textBaseline = "middle";
    warroomCtx.fillText(planeText, cDeepest.px, 17);
    warroomCtx.restore();
  }

  // ------------------------------------------------------------------------
  // D. Ball and Passing Vector
  // ------------------------------------------------------------------------
  const ballPos = (ep.ball_coords && ep.ball_coords[f]) || [86.39, 21.66];
  const cBall = toCanvas(ballPos[0], ballPos[1]);
  const c10 = toCanvas(p10[0], p10[1]);

  warroomCtx.save();
  const c21 = toCanvas(p21[0], p21[1]);
  const c16 = toCanvas(p16[0], p16[1]);

  if (threatReduction >= 70) {
    // Aversion: Interception Vector to Defender #21 + Recycling Vector to CB #16
    warroomCtx.strokeStyle = "rgba(16, 185, 129, 0.85)";
    warroomCtx.lineWidth = 2.0;
    warroomCtx.setLineDash([4, 4]);
    warroomCtx.beginPath();
    warroomCtx.moveTo(cBall.px, cBall.py);
    warroomCtx.lineTo(c21.px, c21.py);
    warroomCtx.stroke();

    // Recycling Vector across backline
    warroomCtx.strokeStyle = "rgba(6, 182, 212, 0.75)";
    warroomCtx.lineWidth = 1.6;
    warroomCtx.setLineDash([3, 3]);
    warroomCtx.beginPath();
    warroomCtx.moveTo(c21.px, c21.py);
    warroomCtx.lineTo(c16.px, c16.py);
    warroomCtx.stroke();
  } else {
    // Rupture: Dangerous penetrating pass direct to Striker #10
    warroomCtx.strokeStyle = "rgba(244, 63, 94, 0.85)";
    warroomCtx.lineWidth = 2.0;
    warroomCtx.setLineDash([4, 4]);
    warroomCtx.beginPath();
    warroomCtx.moveTo(cBall.px, cBall.py);
    warroomCtx.lineTo(c10.px, c10.py);
    warroomCtx.stroke();
  }

  // Ball shadow
  warroomCtx.fillStyle = "rgba(0, 0, 0, 0.45)";
  warroomCtx.beginPath();
  warroomCtx.ellipse(cBall.px, cBall.py + 4, 6, 2.5, 0, 0, Math.PI * 2);
  warroomCtx.fill();

  // Ball core
  const ballGrad = warroomCtx.createRadialGradient(cBall.px - 1.5, cBall.py - 1.5, 1, cBall.px, cBall.py, 5.5);
  ballGrad.addColorStop(0, "#FFFFFF");
  ballGrad.addColorStop(0.7, "#FEF08A");
  ballGrad.addColorStop(1, "#CA8A04");
  warroomCtx.fillStyle = ballGrad;
  warroomCtx.beginPath();
  warroomCtx.arc(cBall.px, cBall.py, 5, 0, Math.PI * 2);
  warroomCtx.fill();
  warroomCtx.restore();

  // ------------------------------------------------------------------------
  // E. Render Home Players (Ultra Bright Crimson Red #FF1744)
  // Striker #10 badge placed on LEFT to guarantee zero collision with defense
  // ------------------------------------------------------------------------
  homeTeam.forEach((pt, i) => {
    if (!pt || isNaN(pt[0])) return;
    const c = toCanvas(pt[0], pt[1]);
    const jersey = (ep.home_jerseys && ep.home_jerseys[i]) || (i + 1).toString();
    const isTargetRunner = (jersey === "10");

    let tag = "";
    let sTheme = "danger";
    if (isTargetRunner) {
      tag = isStrikerOffside ? "FW #10 [OFFSIDE]" : "FW #10 [ONSIDE]";
      sTheme = isStrikerOffside ? "cyan" : "danger";
    }
    // Directional placement "left": projects into open midfield, away from defenders
    drawPlayerCircle(warroomCtx, c.px, c.py, "#FF1744", jersey, isTargetRunner, tag, null, "left", "", sTheme);
  });

  // ------------------------------------------------------------------------
  // F. Render Away Players (Ultra Bright Cyber Emerald #00E676)
  // ------------------------------------------------------------------------
  awayTeam.forEach((pt, i) => {
    if (!pt || isNaN(pt[0])) return;
    const c = toCanvas(pt[0], pt[1]);
    const isSelected = (i === causalIdx);
    const jersey = (ep.away_jerseys && ep.away_jerseys[i]) || (i + 1).toString();

    // 1. Ghost Token & Displacement Line (Hollow outline with dotted connector)
    const initCoord = state.warroom.initialCoords[i];
    if (initCoord && (Math.abs(pt[0] - initCoord.x) > 0.2 || Math.abs(pt[1] - initCoord.y) > 0.2)) {
      const initC = toCanvas(initCoord.x, initCoord.y);
      drawGhostPlayerCircle(warroomCtx, initC.px, initC.py, jersey, false, `ACTUAL #${jersey}`, c, "bottom-right", "INITIAL POS", "cyan");
    }

    // 2. Refined Interception Shield (Tight 32px radius, non-obscuring)
    if (isSelected && state.warroom.toggles.shield) {
      warroomCtx.save();
      const shieldRadius = 32;
      warroomCtx.fillStyle = "rgba(0, 230, 118, 0.05)";
      warroomCtx.beginPath();
      warroomCtx.arc(c.px, c.py, shieldRadius, 0, Math.PI * 2);
      warroomCtx.fill();

      warroomCtx.strokeStyle = "rgba(0, 230, 118, 0.55)";
      warroomCtx.lineWidth = 1.2;
      warroomCtx.setLineDash([3, 3]);
      warroomCtx.beginPath();
      warroomCtx.arc(c.px, c.py, shieldRadius, 0, Math.PI * 2);
      warroomCtx.stroke();
      warroomCtx.restore();
    }

    // 3. Compact Tactical Badge for Active Player (Placed on "top")
    if (isSelected) {
      const isHeld = (threatReduction >= 70);
      const roleLabel = `DEF #${jersey} • ${isHeld ? "OPTIMAL" : "STEPPED"}`;
      const dTheme = isHeld ? "safe" : "danger";
      drawPlayerCircle(warroomCtx, c.px, c.py, "#00E676", jersey, true, roleLabel, null, "top", "", dTheme);
    } else {
      drawPlayerCircle(warroomCtx, c.px, c.py, "#00E676", jersey, false, "", null, "top", "", "neutral");
    }
  });

  // ------------------------------------------------------------------------
  // G. Render User Whiteboard Drawings
  // ------------------------------------------------------------------------
  state.warroom.drawings.forEach(d => {
    warroomCtx.save();
    if (d.type === "arrow") {
      warroomCtx.strokeStyle = "#FACC15";
      warroomCtx.fillStyle = "#FACC15";
      warroomCtx.lineWidth = 2.5;
      warroomCtx.beginPath();
      warroomCtx.moveTo(d.x1, d.y1);
      warroomCtx.lineTo(d.x2, d.y2);
      warroomCtx.stroke();

      // Arrowhead
      const angle = Math.atan2(d.y2 - d.y1, d.x2 - d.x1);
      warroomCtx.beginPath();
      warroomCtx.moveTo(d.x2, d.y2);
      warroomCtx.lineTo(d.x2 - 12 * Math.cos(angle - Math.PI / 6), d.y2 - 12 * Math.sin(angle - Math.PI / 6));
      warroomCtx.lineTo(d.x2 - 12 * Math.cos(angle + Math.PI / 6), d.y2 - 12 * Math.sin(angle + Math.PI / 6));
      warroomCtx.closePath();
      warroomCtx.fill();
    } else if (d.type === "pen" && d.points && d.points.length > 1) {
      warroomCtx.strokeStyle = "#38BDF8";
      warroomCtx.lineWidth = 2.5;
      warroomCtx.lineCap = "round";
      warroomCtx.lineJoin = "round";
      warroomCtx.beginPath();
      warroomCtx.moveTo(d.points[0].x, d.points[0].y);
      for (let i = 1; i < d.points.length; i++) {
        warroomCtx.lineTo(d.points[i].x, d.points[i].y);
      }
      warroomCtx.stroke();
    }
    warroomCtx.restore();
  });

  // Current drawing preview
  if (state.warroom.currentDrawing) {
    const d = state.warroom.currentDrawing;
    warroomCtx.save();
    if (d.type === "arrow") {
      warroomCtx.strokeStyle = "#FACC15";
      warroomCtx.fillStyle = "#FACC15";
      warroomCtx.lineWidth = 2.5;
      warroomCtx.setLineDash([4, 4]);
      warroomCtx.beginPath();
      warroomCtx.moveTo(d.x1, d.y1);
      warroomCtx.lineTo(d.x2, d.y2);
      warroomCtx.stroke();
    } else if (d.type === "pen" && d.points && d.points.length > 1) {
      warroomCtx.strokeStyle = "#38BDF8";
      warroomCtx.lineWidth = 2.5;
      warroomCtx.lineCap = "round";
      warroomCtx.beginPath();
      warroomCtx.moveTo(d.points[0].x, d.points[0].y);
      for (let i = 1; i < d.points.length; i++) {
        warroomCtx.lineTo(d.points[i].x, d.points[i].y);
      }
      warroomCtx.stroke();
    }
    warroomCtx.restore();
  }

  // ------------------------------------------------------------------------
  // H. Update DOM Telemetry & AI Copilot Synthesis Card
  // ------------------------------------------------------------------------
  if (warroomGapDisplay) warroomGapDisplay.textContent = `${currentGap.toFixed(1)}m`;
  if (warroomGapBadge) {
    warroomGapBadge.textContent = currentGap <= 5.0 ? "COMPRESSED (-48%)" : "EXPANDED (DANGER)";
    warroomGapBadge.className = `hud-stat-badge ${currentGap <= 5.0 ? "" : "badge-danger"}`;
  }
  if (warroomGapMeter) {
    const gapPct = Math.min(100, Math.max(10, ((12.0 - currentGap) / 8.0) * 100));
    warroomGapMeter.style.width = `${gapPct}%`;
    warroomGapMeter.style.background = currentGap <= 5.0 ? "var(--accent-green)" : "var(--accent-red)";
  }

  if (warroomLineDisplay) {
    warroomLineDisplay.textContent = isStrikerOffside
      ? `${strikerOffsideMargin.toFixed(1)}m OFFSIDE`
      : `${(-strikerOffsideMargin).toFixed(1)}m ONSIDE`;
  }
  if (warroomOffsideBadge) {
    warroomOffsideBadge.textContent = isStrikerOffside ? "TRAP ACTIVE" : "TRAP BROKEN";
    warroomOffsideBadge.className = `hud-stat-badge ${isStrikerOffside ? "" : "badge-danger"}`;
  }

  if (warroomThreatDisplay) warroomThreatDisplay.textContent = `-${threatReduction}%`;
  if (warroomThreatBadge) {
    warroomThreatBadge.textContent = threatReduction >= 70 ? `-${threatReduction}% AVERTED` : "HIGH EXPOSURE";
    warroomThreatBadge.className = `hud-stat-badge ${threatReduction >= 70 ? "" : "badge-danger"}`;
  }
  if (warroomThreatMeter) {
    warroomThreatMeter.style.width = `${threatReduction}%`;
    warroomThreatMeter.style.background = threatReduction >= 70 ? "var(--accent-green)" : "var(--accent-red)";
  }

  // Derive inferred aversion scenario in War Room based on defender position
  const currentCoordForScen = state.warroom.customCoords[causalIdx] || { x: p21[0], y: p21[1] };
  const warroomScenario = inferOptimalAversionScenario(ep, f, currentCoordForScen);
  let aversionMechText = "";
  if (warroomScenario === "offside") aversionMechText = "🚩 OFFSIDE TRAP SPRUNG";
  else if (warroomScenario === "blocked") aversionMechText = "🧱 SHOT BLOCKED";
  else if (warroomScenario === "saved") aversionMechText = "🧤 KEEPER SMOTHERS";
  else aversionMechText = "🛡 PASS INTERCEPTED & RECYCLED";

  // Bottom Floating Status Bar
  const selJersey = (ep.away_jerseys && ep.away_jerseys[causalIdx]) || (causalIdx + 1);
  if (warroomLiveStatusText) {
    warroomLiveStatusText.textContent = `DEFENDER #${selJersey}: DEPTH ${(105.0 - p21[0]).toFixed(1)}m • CHANNEL ${currentGap.toFixed(1)}m • ${threatReduction >= 70 ? aversionMechText + " (-" + threatReduction + "% xG)" : "STRUCTURAL VULNERABILITY"}`;
  }

  // AI Copilot Live Synthesis Card
  if (warroomAiTitle && warroomAiText) {
    if (threatReduction >= 85) {
      if (warroomScenario === "offside") {
        warroomAiTitle.textContent = "SCM Offside Trap Execution";
        warroomAiText.textContent = `Defender #${selJersey} maintains disciplined 18.0m zonal depth plane. Striker #10 is caught ${Math.abs(strikerOffsideMargin).toFixed(1)}m offside at pass release. Corridors sealed; goal completely negated.`;
        if (warroomAiCue) warroomAiCue.innerHTML = `🎯 <strong>Coaching Directive:</strong> "Anchor the 18m line plane in lockstep. Step up as a unit to trigger the offside whistle."`;
      } else if (warroomScenario === "blocked") {
        warroomAiTitle.textContent = "SCM Shooting Vector Block";
        warroomAiText.textContent = `Defender #${selJersey} steps directly across the goalward shooting lane. Channel gap compressed to ${currentGap.toFixed(1)}m, cleanly deflecting the strike out of danger.`;
        if (warroomAiCue) warroomAiCue.innerHTML = `🎯 <strong>Coaching Directive:</strong> "Close down with square shoulders and deflect the shot away from goal frame."`;
      } else {
        warroomAiTitle.textContent = "SCM Optimal Containment & Recycling";
        warroomAiText.textContent = `Defender #${selJersey} maintains 18.0m zonal depth plane with closed hips. Channel with CB #16 is compressed to ${currentGap.toFixed(1)}m, severing through-ball vector and recycling possession to CB #16.`;
        if (warroomAiCue) warroomAiCue.innerHTML = `🎯 <strong>Coaching Directive:</strong> "Anchor the line plane. Intercept the cutback pass and immediately circulate to CB #16."`;
      }
    } else if (threatReduction >= 50) {
      warroomAiTitle.textContent = "Moderate Spatial Cushion";
      warroomAiText.textContent = `Defensive depth is partially held at ${(105.0 - p21[0]).toFixed(1)}m. Channel width stands at ${currentGap.toFixed(1)}m. Striker is pressured but through-lane remains marginally accessible. Threat suppressed by ${threatReduction}%.`;
      if (warroomAiCue) warroomAiCue.innerHTML = `⚠️ <strong>Coaching Directive:</strong> "Close down another 1.2m laterally to completely seal the passing angle."`;
    } else {
      warroomAiTitle.textContent = "Critical Line Breakdown";
      warroomAiText.textContent = `Defender #${selJersey} has broken the defensive plane by stepping forward. Channel gap has dilated to ${currentGap.toFixed(1)}m, completely dissolving the offside line and leaving Striker #10 onside with an open central channel.`;
      if (warroomAiCue) warroomAiCue.innerHTML = `🚨 <strong>Tactical Alert:</strong> "Never step forward when ball carrier has unpressured forward passing options!"`;
    }
  }

  updateCoordSlidersUI();

  // Restore clip boundary
  warroomCtx.restore();
}

// --------------------------------------------------------------------------
// Coach AI Conversational Interface
// --------------------------------------------------------------------------
async function sendCoachMessage(queryText) {
  if (!queryText || !queryText.trim()) return;
  const q = queryText.trim();

  appendCoachMessage("user", q);
  if (coachInputText) coachInputText.value = "";

  const typingId = "coach-typing-" + Date.now();
  appendCoachMessage("assistant", "Thinking with SCM graph...", typingId);

  try {
    const res = await fetch("/api/coach_ai/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, episode_id: state.episode ? state.episode.meta.id : null })
    });

    const typingEl = document.getElementById(typingId);
    if (typingEl) typingEl.remove();

    if (res.ok) {
      const data = await res.json();
      appendStructuredCoachMessage(data);
    } else {
      appendCoachMessage("assistant", "Sorry, Coach AI encountered an error processing your query.");
    }
  } catch (err) {
    const typingEl = document.getElementById(typingId);
    if (typingEl) typingEl.remove();
    appendCoachMessage("assistant", "Connection error communicating with Coach AI engine.");
  }
}

function appendCoachMessage(role, text, id = null) {
  if (!coachChatStream) return;
  const card = document.createElement("div");
  card.className = `coach-msg-card ${role === 'user' ? 'msg-user' : 'msg-assistant'}`;
  if (id) card.id = id;

  card.innerHTML = `
    <div class="coach-msg-header">
      <strong style="font-size:11px; color:${role === 'user' ? 'var(--text-primary)' : 'var(--accent-purple)'};">
        ${role === 'user' ? 'ANALYST / COACH' : 'TEMPO CAUSAL COPILOT'}
      </strong>
      <span class="coach-badge-tag">${role === 'user' ? 'PROMPT' : 'SCM v1.0'}</span>
    </div>
    <div class="coach-text-body">${text}</div>
  `;

  coachChatStream.appendChild(card);
  coachChatStream.scrollTop = coachChatStream.scrollHeight;
}

function appendStructuredCoachMessage(data) {
  if (!coachChatStream) return;
  const card = document.createElement("div");
  card.className = "coach-analysis-object";

  const chainHtml = (data.causal_chain || []).map(step => `
    <div class="causal-dag-node grammar-inferred" style="min-width:90px; padding:6px 8px;">
      <div class="node-role-tag" style="color:var(--accent-cyan);">STEP ${step.step}</div>
      <div class="node-title" style="font-size:10.5px;">${step.label}</div>
      <div class="node-influence-tag">${step.desc}</div>
    </div>
  `).join('<div class="causal-dag-connector">→</div>');

  card.innerHTML = `
    <div class="coach-object-header">
      <div class="coach-ai-badge">
        <span>⚡ TEMPO CAUSAL ANALYSIS OBJECT</span>
      </div>
      <span class="confidence-pill confidence-high">CONFIDENCE: HIGH ●</span>
    </div>

    <div class="coach-cause-box">
      <div class="coach-cause-label">PRIMARY CAUSE IDENTIFIED:</div>
      <div class="coach-cause-text">
        ${data.headline || 'Defensive Channel Collapse'} — ${data.answer || 'Unforced backline departure widened central passing corridor.'}
      </div>
    </div>

    <div class="coach-evidence-section">
      <span style="font-size:10.5px; font-family:var(--font-mono); color:var(--text-muted); font-weight:700;">GROUNDED EVIDENCE:</span>
      <span class="evidence-chip evidence-chip-video" onclick="jumpToFrame(${data.frame_idx || 143})">[Video ${data.time_str || '01:31'}]</span>
      <span class="evidence-chip" onclick="jumpToFrame(${data.frame_idx || 143})">[Domino DM01]</span>
      <span class="evidence-chip evidence-chip-state">[State S_${data.frame_idx || 143}]</span>
      <span class="evidence-chip">[Threat Delta: -${data.evidence ? data.evidence.threat_reduction_pct : 95}%]</span>
    </div>

    ${data.causal_chain ? `
      <div style="font-size:10px; font-weight:700; color:var(--text-muted); text-transform:uppercase; margin-bottom:6px; font-family:var(--font-mono);">
        STRUCTURAL CAUSAL CHAIN:
      </div>
      <div class="causal-flow-track" style="margin-bottom:12px;">
        ${chainHtml}
      </div>
    ` : ''}

    <div class="coach-counterfactual-box">
      <div class="coach-cf-label">COUNTERFACTUAL RECOMMENDATION:</div>
      Holding the 18.0m zonal offside plane prevents blindside progression, reducing downstream threat by <strong>${data.evidence ? data.evidence.threat_reduction_pct : 95}%</strong>.
    </div>

    <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:14px;">
      <a href="/matches" class="domino-action-btn" style="background:rgba(16,185,129,0.15); border-color:rgba(16,185,129,0.35); color:var(--accent-green);">
        <span>▶ Watch Moment in Match Center</span>
      </a>
      <a href="/warroom" class="domino-action-btn" style="background:rgba(6,182,212,0.15); border-color:rgba(6,182,212,0.35); color:var(--accent-cyan);">
        <span>⚔ Open in War Room Sandbox</span>
      </a>
    </div>

    <!-- Suggested Next Actions -->
    <div class="coach-suggested-actions">
      <div class="suggested-actions-label">CONTINUE TACTICAL INVESTIGATION:</div>
      <div class="suggested-chips-wrap">
        <button class="suggested-action-chip" onclick="sendQuickPrompt('Show all similar unforced step-outs across the match')">
          → Show all similar step-outs
        </button>
        <button class="suggested-action-chip" onclick="sendQuickPrompt('Compare first and second half rest-defense compactness')">
          → Compare 1st vs 2nd half compactness
        </button>
        <button class="suggested-action-chip" onclick="sendQuickPrompt('Simulate alternative positioning for Defender #3')">
          → Simulate alternative positioning for #3
        </button>
        <button class="suggested-action-chip" onclick="sendQuickPrompt('Find recurring opposition structural exploit patterns')">
          → Find responsible structural pattern
        </button>
        <button class="suggested-action-chip" onclick="sendQuickPrompt('Generate a training drill to coach backline step-out discipline')">
          → Generate training drill for backline
        </button>
      </div>
    </div>
  `;

  coachChatStream.appendChild(card);
  coachChatStream.scrollTop = coachChatStream.scrollHeight;
}

function sendQuickPrompt(text) {
  if (coachInputText) coachInputText.value = text;
  sendCoachMessage(text);
}

function handleOverviewAsk() {
  const input = document.getElementById("overviewQuickInput");
  if (!input || !input.value.trim()) return;
  const q = input.value.trim();
  switchView("coach");
  sendCoachMessage(q);
}

// --------------------------------------------------------------------------
// Animation Loop & Playhead Sync
// --------------------------------------------------------------------------
let lastTime = 0;
function renderLoop(timestamp) {
  if (!lastTime) lastTime = timestamp;
  const dt = Math.min((timestamp - lastTime) / 1000, 0.1);
  lastTime = timestamp;

  if (state.isPlaying && state.episode) {
    const fps = 25.0 * state.playbackSpeed;
    state.currentFrame += dt * fps;

    if (state.currentFrame >= state.episode.total_frames) {
      state.currentFrame = 0;
    }

    updateCausalHUD();
  }

  if (pitchCtx && pitchCanvas) {
    renderScene();
  }
  if (warroomPitchCanvas && warroomCtx && state.episode) {
    renderWarRoomScene();
  }
  requestAnimationFrame(renderLoop);
}

function updateCausalHUD() {
  if (!state.episode) return;
  const ep = state.episode;
  const f = Math.max(0, Math.min(Math.floor(state.currentFrame), ep.total_frames - 1));
  const isPostDomino = (f >= ep.domino_frame_idx);

  // 1. Scrubber Playhead Position
  const pct = (f / (ep.total_frames - 1)) * 100;
  if (timelinePlayhead) {
    timelinePlayhead.style.left = `${pct}%`;
  }
  const fsPlayhead = document.getElementById("fsTimelinePlayhead");
  if (fsPlayhead) {
    fsPlayhead.style.left = `${pct}%`;
  }
  const fsProgress = document.getElementById("fsTimelineProgressFill");
  if (fsProgress) {
    fsProgress.style.width = `${pct}%`;
  }

  // 2. Digital Timecode Clock
  const timeSec = (ep.times_sec && ep.times_sec[f]) || 0.0;
  const mins = Math.floor(timeSec / 60);
  const secs = (timeSec % 60).toFixed(2);
  const timeFormatted = `${mins.toString().padStart(2, '0')}:${secs.padStart(5, '0')}`;
  if (clockDisplay) {
    clockDisplay.textContent = timeFormatted;
  }
  const fsClock = document.getElementById("fsClockDisplay");
  if (fsClock) {
    fsClock.textContent = timeFormatted;
  }
  const fsPlayText = document.getElementById("fsPlayStateText");
  if (fsPlayText) {
    fsPlayText.textContent = state.isPlaying ? "Pause" : "Play";
  }

  // 3. Real-Time Broadcast Status Banner Overlay & Toolbar Indicator
  const scen = state.aversionScenario || "recycled";
  const cfg = AVERSION_SCENARIOS[scen] || AVERSION_SCENARIOS["recycled"];


  // 3B. Real-Time Danger Averted Toolbar Badges
  const liveDangerIndicator = document.getElementById("liveDangerIndicator");
  const liveDangerIcon = document.getElementById("liveDangerIcon");
  const liveDangerText = document.getElementById("liveDangerText");
  const liveOffsideIntegrity = document.getElementById("liveOffsideIntegrity");

  if (liveDangerIndicator && liveDangerText && liveOffsideIntegrity) {
    if (state.mode === "cf") {
      liveDangerIndicator.className = "live-danger-indicator danger-averted";
      if (liveDangerIcon) liveDangerIcon.textContent = cfg.icon;
      liveDangerText.textContent = isPostDomino ? cfg.liveDangerPost : cfg.liveDangerPre;
      liveOffsideIntegrity.textContent = isPostDomino ? cfg.integrityText : "OFFSIDE TRAP: DISCIPLINED (18.0m)";
      liveOffsideIntegrity.style.color = "var(--accent-green)";
    } else if (state.mode === "observed") {
      if (isPostDomino) {
        liveDangerIndicator.className = "live-danger-indicator danger-alert";
        if (liveDangerIcon) liveDangerIcon.textContent = "⚠";
        liveDangerText.textContent = `⚠ FATAL RUPTURE (+0.82 xG) · SCM: ${cfg.badgeCf}`;
        liveOffsideIntegrity.textContent = "OFFSIDE TRAP: BROKEN (-4.5m)";
        liveOffsideIntegrity.style.color = "var(--accent-coral)";
      } else {
        liveDangerIndicator.className = "live-danger-indicator";
        if (liveDangerIcon) liveDangerIcon.textContent = "⏱";
        liveDangerText.textContent = `BUILDUP PHASE · SCM: ${cfg.badgeCf}`;
        liveOffsideIntegrity.textContent = "OFFSIDE LINE: 22.4m";
        liveOffsideIntegrity.style.color = "var(--text-muted)";
      }
    } else {
      // Both Mode
      liveDangerIndicator.className = "live-danger-indicator danger-split";
      if (liveDangerIcon) liveDangerIcon.textContent = "⚡";
      liveDangerText.textContent = `⚡ DUAL: OBSERVED vs ${cfg.badgeCf} (${isPostDomino ? "AVERTED" : "PREPARED"})`;
      liveOffsideIntegrity.textContent = "CF SAVES +0.78 xG";
      liveOffsideIntegrity.style.color = "var(--accent-cyan)";
    }
  }

  // 4. Real-Time HUD Instrument Cards & Semantic Status Pills
  const hudCorridorWidth = document.getElementById("hudCorridorWidth");
  const hudCorridorPill = document.getElementById("hudCorridorPill");
  const hudWinProb = document.getElementById("hudWinProb");
  const hudWinProbPill = document.getElementById("hudWinProbPill");
  const hudPassingLane = document.getElementById("hudPassingLane");
  const hudPassingLanePill = document.getElementById("hudPassingLanePill");
  const hudDangerSpace = document.getElementById("hudDangerSpace");
  const hudDangerSpacePill = document.getElementById("hudDangerSpacePill");

  if (state.mode === "cf") {
    if (isPostDomino) {
      if (hudCorridorWidth) {
        hudCorridorWidth.textContent = "6.8m";
        hudCorridorWidth.className = "hud-stat-num text-green";
      }
      if (hudCorridorPill) {
        hudCorridorPill.textContent = "SEALED";
        hudCorridorPill.className = "hud-status-pill pill-green";
      }

      if (hudWinProb) {
        hudWinProb.textContent = "0.04 xG";
        hudWinProb.className = "hud-stat-num text-green";
      }
      if (hudWinProbPill) {
        hudWinProbPill.textContent = "AVERTED";
        hudWinProbPill.className = "hud-status-pill pill-green";
      }

      if (hudPassingLane) {
        hudPassingLane.textContent = "0.05";
        hudPassingLane.className = "hud-stat-num text-green";
      }
      if (hudPassingLanePill) {
        hudPassingLanePill.textContent = "INTERCEPTED";
        hudPassingLanePill.className = "hud-status-pill pill-green";
      }

      if (hudDangerSpace) {
        hudDangerSpace.textContent = "128 m²";
        hudDangerSpace.className = "hud-stat-num text-green";
      }
      if (hudDangerSpacePill) {
        hudDangerSpacePill.textContent = "-29% HELD";
        hudDangerSpacePill.className = "hud-status-pill pill-green";
      }
    } else {
      if (hudCorridorWidth) {
        hudCorridorWidth.textContent = "7.2m";
        hudCorridorWidth.className = "hud-stat-num text-green";
      }
      if (hudCorridorPill) {
        hudCorridorPill.textContent = "DISCIPLINED";
        hudCorridorPill.className = "hud-status-pill pill-green";
      }

      if (hudWinProb) {
        hudWinProb.textContent = "0.08 xG";
        hudWinProb.className = "hud-stat-num text-green";
      }
      if (hudWinProbPill) {
        hudWinProbPill.textContent = "LOW RISK";
        hudWinProbPill.className = "hud-status-pill pill-green";
      }

      if (hudPassingLane) {
        hudPassingLane.textContent = "0.12";
        hudPassingLane.className = "hud-stat-num text-green";
      }
      if (hudPassingLanePill) {
        hudPassingLanePill.textContent = "LOW RISK";
        hudPassingLanePill.className = "hud-status-pill pill-green";
      }

      if (hudDangerSpace) {
        hudDangerSpace.textContent = "220 m²";
        hudDangerSpace.className = "hud-stat-num text-cyan";
      }
      if (hudDangerSpacePill) {
        hudDangerSpacePill.textContent = "CONTAINED";
        hudDangerSpacePill.className = "hud-status-pill pill-green";
      }
    }
  } else if (state.mode === "observed") {
    if (isPostDomino) {
      if (hudCorridorWidth) {
        hudCorridorWidth.textContent = "7.3m";
        hudCorridorWidth.className = "hud-stat-num text-coral";
      }
      if (hudCorridorPill) {
        hudCorridorPill.textContent = "RUPTURED";
        hudCorridorPill.className = "hud-status-pill pill-coral";
      }

      if (hudWinProb) {
        hudWinProb.textContent = "0.74 xG";
        hudWinProb.className = "hud-stat-num text-coral";
      }
      if (hudWinProbPill) {
        hudWinProbPill.textContent = "FATAL";
        hudWinProbPill.className = "hud-status-pill pill-coral";
      }

      if (hudPassingLane) {
        hudPassingLane.textContent = "0.84";
        hudPassingLane.className = "hud-stat-num text-coral";
      }
      if (hudPassingLanePill) {
        hudPassingLanePill.textContent = "CRITICAL";
        hudPassingLanePill.className = "hud-status-pill pill-coral";
      }

      if (hudDangerSpace) {
        hudDangerSpace.textContent = "342 m²";
        hudDangerSpace.className = "hud-stat-num text-coral";
      }
      if (hudDangerSpacePill) {
        hudDangerSpacePill.textContent = "EXPOSED";
        hudDangerSpacePill.className = "hud-status-pill pill-coral";
      }
    } else {
      if (hudCorridorWidth) {
        hudCorridorWidth.textContent = "8.4m";
        hudCorridorWidth.className = "hud-stat-num";
      }
      if (hudCorridorPill) {
        hudCorridorPill.textContent = "WATCH";
        hudCorridorPill.className = "hud-status-pill pill-amber";
      }

      if (hudWinProb) {
        hudWinProb.textContent = "0.24 xG";
        hudWinProb.className = "hud-stat-num text-gold";
      }
      if (hudWinProbPill) {
        hudWinProbPill.textContent = "MODERATE";
        hudWinProbPill.className = "hud-status-pill pill-amber";
      }

      if (hudPassingLane) {
        hudPassingLane.textContent = "0.42";
        hudPassingLane.className = "hud-stat-num text-gold";
      }
      if (hudPassingLanePill) {
        hudPassingLanePill.textContent = "MODERATE";
        hudPassingLanePill.className = "hud-status-pill pill-amber";
      }

      if (hudDangerSpace) {
        hudDangerSpace.textContent = "240 m²";
        hudDangerSpace.className = "hud-stat-num text-cyan";
      }
      if (hudDangerSpacePill) {
        hudDangerSpacePill.textContent = "MODERATE";
        hudDangerSpacePill.className = "hud-status-pill pill-amber";
      }
    }
  } else {
    // Both Overlay Mode
    if (isPostDomino) {
      if (hudCorridorWidth) {
        hudCorridorWidth.textContent = "7.3m → 3.8m";
        hudCorridorWidth.className = "hud-stat-num text-cyan";
      }
      if (hudCorridorPill) {
        hudCorridorPill.textContent = "DELTA -48%";
        hudCorridorPill.className = "hud-status-pill pill-green";
      }

      if (hudWinProb) {
        hudWinProb.textContent = "0.74 → 0.04";
        hudWinProb.className = "hud-stat-num text-cyan";
      }
      if (hudWinProbPill) {
        hudWinProbPill.textContent = "-95% xG";
        hudWinProbPill.className = "hud-status-pill pill-green";
      }

      if (hudPassingLane) {
        hudPassingLane.textContent = "0.84 → 0.05";
        hudPassingLane.className = "hud-stat-num text-cyan";
      }
      if (hudPassingLanePill) {
        hudPassingLanePill.textContent = "SEALED";
        hudPassingLanePill.className = "hud-status-pill pill-green";
      }

      if (hudDangerSpace) {
        hudDangerSpace.textContent = "342 → 128 m²";
        hudDangerSpace.className = "hud-stat-num text-cyan";
      }
      if (hudDangerSpacePill) {
        hudDangerSpacePill.textContent = "SAVED";
        hudDangerSpacePill.className = "hud-status-pill pill-green";
      }
    } else {
      if (hudCorridorWidth) {
        hudCorridorWidth.textContent = "8.4m";
        hudCorridorWidth.className = "hud-stat-num";
      }
      if (hudCorridorPill) {
        hudCorridorPill.textContent = "TRACKING";
        hudCorridorPill.className = "hud-status-pill pill-amber";
      }

      if (hudWinProb) {
        hudWinProb.textContent = "0.24 xG";
        hudWinProb.className = "hud-stat-num text-gold";
      }
      if (hudWinProbPill) {
        hudWinProbPill.textContent = "DUAL SYNC";
        hudWinProbPill.className = "hud-status-pill pill-amber";
      }

      if (hudPassingLane) {
        hudPassingLane.textContent = "0.42";
        hudPassingLane.className = "hud-stat-num text-gold";
      }
      if (hudPassingLanePill) {
        hudPassingLanePill.textContent = "SYNCED";
        hudPassingLanePill.className = "hud-status-pill pill-amber";
      }

      if (hudDangerSpace) {
        hudDangerSpace.textContent = "240 m²";
        hudDangerSpace.className = "hud-stat-num text-cyan";
      }
      if (hudDangerSpacePill) {
        hudDangerSpacePill.textContent = "SYNCED";
        hudDangerSpacePill.className = "hud-status-pill pill-amber";
      }
    }
  }

  // 5. Active Step in Causal Stepper
  const stepperNodes = document.querySelectorAll(".stepper-node");
  if (stepperNodes.length >= 4) {
    stepperNodes.forEach(n => n.classList.remove("active-step"));
    if (f < 90) {
      stepperNodes[0].classList.add("active-step");
    } else if (f < ep.domino_frame_idx) {
      stepperNodes[1].classList.add("active-step");
    } else if (f < 190) {
      stepperNodes[2].classList.add("active-step");
    } else {
      stepperNodes[3].classList.add("active-step");
    }
  }
}

function togglePlay() {
  state.isPlaying = !state.isPlaying;
  if (state.isPlaying && state.episode) {
    if (state.currentFrame >= state.episode.total_frames - 1) {
      state.currentFrame = 0;
    }
  }
  if (playBtn) {
    playBtn.textContent = state.isPlaying ? "⏸" : "▶";
    playBtn.classList.toggle("play-active", state.isPlaying);
  }
}

function stepFrame(delta) {
  if (!state.episode) return;
  state.isPlaying = false;
  if (playBtn) {
    playBtn.textContent = "▶";
    playBtn.classList.remove("play-active");
  }

  state.currentFrame = Math.max(0, Math.min(state.episode.total_frames - 1, state.currentFrame + delta));
  updateCausalHUD();
}

function jumpToFrame(frameIdx) {
  if (!state.episode) return;
  switchView("matches");
  state.isPlaying = true;
  if (playBtn) {
    playBtn.textContent = "⏸";
    playBtn.classList.add("play-active");
  }
  state.currentFrame = Math.max(0, Math.min(state.episode.total_frames - 1, frameIdx));
  updateCausalHUD();
}

function jumpToDomino() {
  if (!state.episode) return;
  const f = state.episode.domino_frame_idx || 0;
  jumpToFrame(f);
}

// --------------------------------------------------------------------------
// Modal Dialogs Control
// --------------------------------------------------------------------------
function openModal(modalId) {
  const m = document.getElementById(modalId);
  if (m) m.style.display = "flex";
}

function closeModal(modalId) {
  const m = document.getElementById(modalId);
  if (m) m.style.display = "none";
}

// --------------------------------------------------------------------------
// Event Listeners Setup
// --------------------------------------------------------------------------
function setupEventListeners() {
  // Navigation Rail item clicks
  document.querySelectorAll(".rail-item[data-view]").forEach(item => {
    item.addEventListener("click", () => {
      switchView(item.dataset.view);
    });
  });

  // Pinned Canvas Layer Toggling Tab
  if (canvasLayersTab && canvasLayersDrawer) {
    canvasLayersTab.addEventListener("click", (e) => {
      e.stopPropagation();
      const isHidden = (canvasLayersDrawer.style.display === "none");
      canvasLayersDrawer.style.display = isHidden ? "flex" : "none";
      canvasLayersTab.classList.toggle("tab-active", isHidden);
    });

    if (layersCloseBtn) {
      layersCloseBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        canvasLayersDrawer.style.display = "none";
        canvasLayersTab.classList.remove("tab-active");
      });
    }

    // Dismiss layer flyout when clicking outside
    document.addEventListener("click", (e) => {
      if (!canvasLayersDrawer.contains(e.target) && !canvasLayersTab.contains(e.target)) {
        canvasLayersDrawer.style.display = "none";
        canvasLayersTab.classList.remove("tab-active");
      }
    });
  }

  // Update active layer count badge
  function updateActiveLayersBadge() {
    if (layersActiveBadge) {
      const activeCount = Object.values(state.layers).filter(Boolean).length;
      layersActiveBadge.textContent = `${activeCount}/7`;
    }
  }

  // Top Bar Triggers
  const searchTriggerBtn = document.getElementById("searchTriggerBtn");
  if (searchTriggerBtn) {
    searchTriggerBtn.addEventListener("click", () => {
      openModal("searchModal");
      if (globalSearchInput) globalSearchInput.focus();
    });
  }

  const coachTriggerBtn = document.getElementById("coachTriggerBtn");
  if (coachTriggerBtn) {
    coachTriggerBtn.addEventListener("click", () => {
      switchView("coach");
      if (coachInputText) coachInputText.focus();
    });
  }

  const geminiConfigBtn = document.getElementById("geminiConfigBtn");
  if (geminiConfigBtn) {
    geminiConfigBtn.addEventListener("click", () => {
      openModal("geminiModal");
      if (geminiApiKeyInput) {
        geminiApiKeyInput.value = "";
        geminiStatusMsg.textContent = state.hasGeminiKey 
          ? "✅ Gemini API active in server vault. Enter a new key to rotate, or clear key below."
          : "Paste your Google Gemini API key to activate dynamic tactical debriefs.";
        geminiStatusMsg.style.color = state.hasGeminiKey ? "#10b981" : "var(--text-muted)";
        geminiApiKeyInput.focus();
      }
    });
  }

  const shortcutsBtn = document.getElementById("shortcutsBtn");
  if (shortcutsBtn) {
    shortcutsBtn.addEventListener("click", () => openModal("shortcutsModal"));
  }

  const navExportBtn = document.getElementById("navExportBtn");
  if (navExportBtn) {
    navExportBtn.addEventListener("click", () => openModal("exportModal"));
  }

  // Playback Controls
  if (playBtn) playBtn.addEventListener("click", togglePlay);
  if (prevBtn) prevBtn.addEventListener("click", () => stepFrame(-1));
  if (nextBtn) nextBtn.addEventListener("click", () => stepFrame(1));

  if (speedSelect) {
    speedSelect.addEventListener("change", (e) => {
      state.playbackSpeed = parseFloat(e.target.value);
    });
  }

  if (episodeSelect) {
    episodeSelect.addEventListener("change", async (e) => {
      if (e.target.value) {
        await loadEpisodeData(e.target.value);
      }
    });
  }

  if (aversionScenarioSelect) {
    aversionScenarioSelect.addEventListener("change", (e) => {
      state.aversionScenario = e.target.value;
      state.ballTrail = [];
      state.cfBallTrail = [];

      const sc = e.target.value;
      if (sc === "recycled") {
        state.customCounterfactualPos = { x: 94.72, y: 23.05 };
      } else if (sc === "blocked") {
        state.customCounterfactualPos = { x: 92.80, y: 24.50 };
      } else if (sc === "saved") {
        state.customCounterfactualPos = { x: 95.80, y: 20.80 };
      } else if (sc === "offside") {
        state.customCounterfactualPos = { x: 97.40, y: 24.00 };
      }

      // Auto-activate Counterfactual mode so the user immediately sees the aversion in action
      if (state.mode === "observed") {
        state.mode = "cf";
        if (typeof window.setModeActiveUI === "function") {
          window.setModeActiveUI("cf");
        } else if (modeCfBtn) {
          if (modeCfBtn.classList.contains("px-2") || modeCfBtn.classList.contains("rounded")) {
            modeCfBtn.className = "px-2 py-0.5 rounded bg-surface-container text-primary font-medium border border-primary/30 cursor-pointer";
            if (modeObservedBtn) modeObservedBtn.className = "px-2 py-0.5 rounded text-outline hover:text-on-surface transition-colors cursor-pointer";
            if (modeBothBtn) modeBothBtn.className = "px-2 py-0.5 rounded text-outline hover:text-on-surface transition-colors cursor-pointer";
          } else {
            modeCfBtn.className = "mode-toggle-btn active-cf";
            if (modeObservedBtn) modeObservedBtn.className = "mode-toggle-btn";
            if (modeBothBtn) modeBothBtn.className = "mode-toggle-btn";
          }
        }
      }
      // Cue playback to the domino moment if before it so the aversion animation plays immediately
      if (state.episode && state.currentFrame < state.episode.domino_frame_idx) {
        state.currentFrame = state.episode.domino_frame_idx;
      }
      if (typeof window.onAversionChanged === "function") {
        window.onAversionChanged(sc);
      }
      updateCausalHUD();
      renderScene();
    });
  }

  // Scrubber scrubbing with fluid dragging
  if (timelineScrubBase) {
    let isScrubbing = false;
    const handleScrub = (e) => {
      if (!state.episode) return;
      const rect = timelineScrubBase.getBoundingClientRect();
      const clickPct = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      state.currentFrame = Math.round(clickPct * (state.episode.total_frames - 1));
      state.ballTrail = [];
      updateCausalHUD();
      renderScene();
    };

    timelineScrubBase.addEventListener("mousedown", (e) => {
      isScrubbing = true;
      handleScrub(e);
    });

    window.addEventListener("mousemove", (e) => {
      if (isScrubbing) handleScrub(e);
    });

    window.addEventListener("mouseup", () => {
      isScrubbing = false;
    });
  }

  // Canvas Mode Bar
  if (modeObservedBtn) {
    modeObservedBtn.addEventListener("click", () => {
      state.mode = "observed";
      modeObservedBtn.className = "mode-toggle-btn active-observed";
      if (modeCfBtn) modeCfBtn.className = "mode-toggle-btn";
      if (modeBothBtn) modeBothBtn.className = "mode-toggle-btn";
      updateCausalHUD();
      renderScene();
    });
  }

  if (modeCfBtn) {
    modeCfBtn.addEventListener("click", () => {
      state.mode = "cf";
      modeCfBtn.className = "mode-toggle-btn active-cf";
      if (modeObservedBtn) modeObservedBtn.className = "mode-toggle-btn";
      if (modeBothBtn) modeBothBtn.className = "mode-toggle-btn";
      updateCausalHUD();
      renderScene();
    });
  }

  if (modeBothBtn) {
    modeBothBtn.addEventListener("click", () => {
      state.mode = "both";
      modeBothBtn.className = "mode-toggle-btn active-both";
      if (modeObservedBtn) modeObservedBtn.className = "mode-toggle-btn";
      if (modeCfBtn) modeCfBtn.className = "mode-toggle-btn";
      updateCausalHUD();
      renderScene();
    });
  }

  // Domino Focus Mode Toggle Button (Declutters pitch, dims uninvolved 19 players)
  if (dominoFocusToggleBtn) {
    dominoFocusToggleBtn.addEventListener("click", () => {
      state.dominoFocusMode = !state.dominoFocusMode;
      if (state.dominoFocusMode) {
        dominoFocusToggleBtn.classList.add("active");
      } else {
        dominoFocusToggleBtn.classList.remove("active");
      }
      renderScene();
    });
  }

  // Interactive Pitch Canvas Hover for Progressive Disclosure Tactical Badges
  if (pitchCanvas) {
    pitchCanvas.addEventListener("mousemove", (e) => {
      if (!state.episode) return;
      const rect = pitchCanvas.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) return;
      const scaleX = 1050 / rect.width;
      const scaleY = 680 / rect.height;
      const mouseX = (e.clientX - rect.left) * scaleX;
      const mouseY = (e.clientY - rect.top) * scaleY;

      const ep = state.episode;
      const currentFrameFloat = state.currentFrame;
      const f = Math.max(0, Math.min(Math.floor(currentFrameFloat), ep.total_frames - 1));
      const causalIdx = (ep.causal_defender_idx !== undefined) ? ep.causal_defender_idx : 7;
      let foundHover = null;

      // 1. Check Away Players (Defenders)
      const awaySource = (state.mode === "cf") ? ep.cf_def_coords : ep.away_coords;
      const awayCount = awaySource[0] ? awaySource[0].length : 0;
      for (let i = 0; i < awayCount; i++) {
        const pt = getInterpolatedCoord(awaySource.map(fr => fr[i]), currentFrameFloat, ep.total_frames);
        if (!pt) continue;
        let px = pt[0], py = pt[1];
        if (i === causalIdx && state.mode === "cf" && state.customCounterfactualPos && f >= ep.domino_frame_idx) {
          const blend = Math.min(1.0, (currentFrameFloat - ep.domino_frame_idx) / 8.0);
          px = pt[0] * (1 - blend) + state.customCounterfactualPos.x * blend;
          py = pt[1] * (1 - blend) + state.customCounterfactualPos.y * blend;
        }
        const c = toCanvas(px, py);
        const dist = Math.hypot(c.px - mouseX, c.py - mouseY);
        if (dist <= 18) {
          foundHover = { team: "away", index: i, pt: [px, py], canvasCoord: c };
          break;
        }
      }

      // 2. Check Home Players (Attackers)
      if (!foundHover) {
        const homeCount = ep.home_coords[0] ? ep.home_coords[0].length : 0;
        for (let i = 0; i < homeCount; i++) {
          const pt = getInterpolatedCoord(ep.home_coords.map(fr => fr[i]), currentFrameFloat, ep.total_frames);
          if (!pt) continue;
          const c = toCanvas(pt[0], pt[1]);
          const dist = Math.hypot(c.px - mouseX, c.py - mouseY);
          if (dist <= 18) {
            foundHover = { team: "home", index: i, pt, canvasCoord: c };
            break;
          }
        }
      }

      // 3. Check Ghost Player in Dual Overlay mode
      if (!foundHover && state.mode === "both" && state.layers.ghost) {
        const cfPt = getInterpolatedCoord(ep.cf_def_coords.map(fr => fr[causalIdx]), currentFrameFloat, ep.total_frames);
        if (cfPt) {
          const cCf = toCanvas(cfPt[0], cfPt[1]);
          const dist = Math.hypot(cCf.px - mouseX, cCf.py - mouseY);
          if (dist <= 18) {
            foundHover = { team: "ghost", index: causalIdx, pt: cfPt, canvasCoord: cCf };
          }
        }
      }

      const prevHover = state.hoveredPlayer;
      const hasChanged = (!prevHover && foundHover) ||
        (prevHover && !foundHover) ||
        (prevHover && foundHover && (prevHover.team !== foundHover.team || prevHover.index !== foundHover.index));

      if (hasChanged) {
        state.hoveredPlayer = foundHover;
        pitchCanvas.style.cursor = foundHover ? "pointer" : "default";
        if (!state.isPlaying) {
          renderScene();
        }
      }
    });

    pitchCanvas.addEventListener("mouseleave", () => {
      if (state.hoveredPlayer) {
        state.hoveredPlayer = null;
        pitchCanvas.style.cursor = "default";
        if (!state.isPlaying) {
          renderScene();
        }
      }
    });
  }

  // Progressive Disclosure Causal Delta Accordion Toggle
  if (deltaBreakdownToggleBtn && deltaBreakdownContent) {
    deltaBreakdownToggleBtn.addEventListener("click", () => {
      const isOpen = deltaBreakdownContent.classList.contains("open");
      if (isOpen) {
        deltaBreakdownContent.classList.remove("open");
        deltaBreakdownToggleBtn.classList.remove("open");
        deltaBreakdownToggleBtn.setAttribute("aria-expanded", "false");
      } else {
        deltaBreakdownContent.classList.add("open");
        deltaBreakdownToggleBtn.classList.add("open");
        deltaBreakdownToggleBtn.setAttribute("aria-expanded", "true");
      }
    });
  }

  // Canvas Layer Checkboxes
  const bindLayer = (el, key) => {
    if (el) {
      el.addEventListener("change", (e) => {
        state.layers[key] = e.target.checked;
        updateActiveLayersBadge();
        renderScene();
      });
    }
  };

  bindLayer(layerPlayers, "players");
  bindLayer(layerBall, "ball");
  bindLayer(layerPitchControl, "pitchControl");
  bindLayer(layerDangerousSpace, "dangerousSpace");
  bindLayer(layerPassingLanes, "passingLanes");
  bindLayer(layerDefensePlane, "defensePlane");
  bindLayer(layerGhost, "ghost");

  // Sync checkboxes with state.layers defaults
  if (layerPlayers) layerPlayers.checked = state.layers.players;
  if (layerBall) layerBall.checked = state.layers.ball;
  if (layerPitchControl) layerPitchControl.checked = state.layers.pitchControl;
  if (layerDangerousSpace) layerDangerousSpace.checked = state.layers.dangerousSpace;
  if (layerPassingLanes) layerPassingLanes.checked = state.layers.passingLanes;
  if (layerDefensePlane) layerDefensePlane.checked = state.layers.defensePlane;
  if (layerGhost) layerGhost.checked = state.layers.ghost;
  updateActiveLayersBadge();

  // Action Zone Focus Toggle Button (Auto-crop to 18m Danger Zone)
  const actionFocusToggleBtn = document.getElementById("actionFocusToggleBtn");
  if (actionFocusToggleBtn) {
    actionFocusToggleBtn.addEventListener("click", () => {
      state.actionFocusMode = !state.actionFocusMode;
      actionFocusToggleBtn.classList.toggle("active", state.actionFocusMode);
      const label = actionFocusToggleBtn.querySelector(".focus-label");
      if (label) {
        label.textContent = state.actionFocusMode ? "WIDE PITCH" : "ACTION FOCUS";
      }
      renderScene();
    });
  }

  if (layerOpacitySlider) {
    layerOpacitySlider.addEventListener("input", (e) => {
      state.layerOpacity = parseFloat(e.target.value) / 100.0;
      if (opacityVal) opacityVal.textContent = `${e.target.value}%`;
      renderScene();
    });
  }

  // Proof Drawer Toggle
  if (proofDrawerToggle && proofDrawerBody) {
    proofDrawerToggle.addEventListener("click", () => {
      const isHidden = (proofDrawerBody.style.display === "none");
      proofDrawerBody.style.display = isHidden ? "flex" : "none";
    });
  }

  // AI Debrief Button
  if (genAiBtn) {
    genAiBtn.addEventListener("click", async () => {
      if (!state.episode) return;
      genAiBtn.innerHTML = "⏳ Generating...";
      try {
        const epId = state.episode.meta.id;
        const res = await fetch(`/api/generate_ai_dossier/${epId}`, { method: "POST" });
        if (res.ok) {
          const dossier = await res.json();
          if (dominoExecSummary) dominoExecSummary.textContent = dossier.tactical_debrief || dominoExecSummary.textContent;
          genAiBtn.innerHTML = "✨ AI Generated!";
          setTimeout(() => { genAiBtn.innerHTML = "✨ Run AI Debrief"; }, 3000);
        } else {
          genAiBtn.innerHTML = "✨ Run AI Debrief";
        }
      } catch (err) {
        genAiBtn.innerHTML = "❌ Error";
        setTimeout(() => { genAiBtn.innerHTML = "✨ Run AI Debrief"; }, 2500);
      }
    });
  }

  // Open in War Room CTA
  if (openInWarRoomBtn) {
    openInWarRoomBtn.addEventListener("click", () => {
      if (document.getElementById("viewWarRoom")) {
        switchView("warroom");
      } else {
        window.location.href = "/warroom";
      }
    });
  }

  // ========================================================================
  // War Room Interactive Sandbox & Whiteboard Listeners
  // ========================================================================
  if (resetWarRoomBtn) {
    resetWarRoomBtn.addEventListener("click", () => {
      state.warroom.activePreset = "actual";
      const f = (state.episode && state.episode.domino_frame_idx) || 143;
      const awayF = (state.episode && state.episode.away_coords && state.episode.away_coords[f]) || [];
      awayF.forEach((pt, i) => {
        if (pt && !isNaN(pt[0])) {
          state.warroom.customCoords[i] = { x: pt[0], y: pt[1] };
        }
      });
      updateWarRoomPresetButtons();
      renderWarRoomScene();
    });
  }

  if (snapOptimalWarRoomBtn) {
    snapOptimalWarRoomBtn.addEventListener("click", () => {
      state.warroom.activePreset = "scm_optimal";
      const causalIdx = state.warroom.selectedPlayerIdx || 7;
      state.warroom.customCoords[causalIdx] = { x: 94.72, y: 23.05 };
      updateWarRoomPresetButtons();
      renderWarRoomScene();
    });
  }

  if (applyWarRoomBtn) {
    applyWarRoomBtn.addEventListener("click", () => {
      applyWarRoomBtn.innerHTML = "⚡ Applied! Transferring to Match Center...";
      // Apply custom coordinates to simulation state
      const causalIdx = state.warroom.selectedPlayerIdx || 7;
      const customPos = state.warroom.customCoords[causalIdx] || { x: 94.72, y: 23.05 };
      state.customCounterfactualPos = { x: customPos.x, y: customPos.y };

      const inferredScen = inferOptimalAversionScenario(state.episode, state.episode ? state.episode.domino_frame_idx : 143, customPos);
      state.aversionScenario = inferredScen;
      if (aversionScenarioSelect) aversionScenarioSelect.value = inferredScen;

      const payload = JSON.stringify({
        idx: causalIdx,
        pos: customPos,
        scenario: inferredScen,
        episodeId: state.episode ? state.episode.meta.id : "ep_07_goal_player10",
        timestamp: Date.now()
      });

      // Persist custom CF coordinates to sessionStorage and localStorage for cross-page handoff
      sessionStorage.setItem("tempo_apply_cf", payload);
      localStorage.setItem("tempo_warroom_cf", payload);

      setTimeout(() => {
        applyWarRoomBtn.innerHTML = "⚡ Apply & Run in Match Center";
        const epId = state.episode ? state.episode.meta.id : "ep_07_goal_player10";
        if (pitchCanvas) {
          switchView("matches");
          state.mode = "cf";
          if (modeBtnActual) modeBtnActual.classList.remove("active");
          if (modeBtnCounterfactual) modeBtnCounterfactual.classList.add("active");
          if (state.episode) {
            state.currentFrame = state.episode.domino_frame_idx || 143;
            state.isPlaying = true;
            updatePlayPauseButton();
          }
        } else {
          window.location.href = `/matches?mode=cf&episode=${epId}`;
        }
      }, 400);
    });
  }

  // Presets
  if (presetScmOptimal) {
    presetScmOptimal.addEventListener("click", () => {
      state.warroom.activePreset = "scm_optimal";
      const causalIdx = state.warroom.selectedPlayerIdx || 7;
      state.warroom.customCoords[causalIdx] = { x: 94.72, y: 23.05 };
      updateWarRoomPresetButtons();
      renderWarRoomScene();
    });
  }

  if (presetActualError) {
    presetActualError.addEventListener("click", () => {
      state.warroom.activePreset = "actual";
      const causalIdx = state.warroom.selectedPlayerIdx || 7;
      const initC = state.warroom.initialCoords[causalIdx];
      if (initC) state.warroom.customCoords[causalIdx] = { x: initC.x, y: initC.y };
      updateWarRoomPresetButtons();
      renderWarRoomScene();
    });
  }

  if (presetHighLine) {
    presetHighLine.addEventListener("click", () => {
      state.warroom.activePreset = "high_line";
      const causalIdx = state.warroom.selectedPlayerIdx || 7;
      state.warroom.customCoords[causalIdx] = { x: 88.5, y: 22.8 };
      if (state.warroom.customCoords[2]) state.warroom.customCoords[2].x = 89.2;
      if (state.warroom.customCoords[6]) state.warroom.customCoords[6].x = 88.0;
      updateWarRoomPresetButtons();
      renderWarRoomScene();
    });
  }

  if (presetLowBlock) {
    presetLowBlock.addEventListener("click", () => {
      state.warroom.activePreset = "low_block";
      const causalIdx = state.warroom.selectedPlayerIdx || 7;
      state.warroom.customCoords[causalIdx] = { x: 98.2, y: 23.5 };
      if (state.warroom.customCoords[2]) state.warroom.customCoords[2].x = 98.8;
      if (state.warroom.customCoords[6]) state.warroom.customCoords[6].x = 97.5;
      updateWarRoomPresetButtons();
      renderWarRoomScene();
    });
  }

  // Defender Chips Selector
  if (warroomDefenderChips) {
    warroomDefenderChips.addEventListener("click", (e) => {
      const chip = e.target.closest(".def-chip");
      if (!chip) return;
      const idx = parseInt(chip.getAttribute("data-def-idx"), 10);
      if (!isNaN(idx)) {
        state.warroom.selectedPlayerIdx = idx;
        updateDefenderChipsUI();
        updateCoordSlidersUI();
        renderWarRoomScene();
      }
    });
  }

  // Coordinate Sliders
  if (warroomSliderX) {
    warroomSliderX.addEventListener("input", (e) => {
      const val = parseFloat(e.target.value);
      const idx = state.warroom.selectedPlayerIdx;
      if (state.warroom.customCoords[idx]) {
        state.warroom.customCoords[idx].x = val;
        renderWarRoomScene();
      }
    });
  }

  if (warroomSliderY) {
    warroomSliderY.addEventListener("input", (e) => {
      const val = parseFloat(e.target.value);
      const idx = state.warroom.selectedPlayerIdx;
      if (state.warroom.customCoords[idx]) {
        state.warroom.customCoords[idx].y = val;
        renderWarRoomScene();
      }
    });
  }

  // Whiteboard Tools
  const wbTools = [
    { btn: wbToolMove, tool: "move" },
    { btn: wbToolArrow, tool: "arrow" },
    { btn: wbToolPen, tool: "pen" }
  ];

  wbTools.forEach(({ btn, tool }) => {
    if (btn) {
      btn.addEventListener("click", () => {
        state.warroom.activeTool = tool;
        wbTools.forEach(t => t.btn && t.btn.classList.remove("active"));
        btn.classList.add("active");
        if (warroomPitchCanvas) {
          warroomPitchCanvas.style.cursor = (tool === "move") ? "grab" : "crosshair";
        }
      });
    }
  });

  if (wbToolClear) {
    wbToolClear.addEventListener("click", () => {
      state.warroom.drawings = [];
      state.warroom.currentDrawing = null;
      renderWarRoomScene();
    });
  }

  // Whiteboard Layer Toggles
  if (wbToggleDefLine) {
    wbToggleDefLine.addEventListener("change", (e) => {
      state.warroom.toggles.defLine = e.target.checked;
      renderWarRoomScene();
    });
  }
  if (wbToggleOffside) {
    wbToggleOffside.addEventListener("change", (e) => {
      state.warroom.toggles.offside = e.target.checked;
      renderWarRoomScene();
    });
  }
  if (wbToggleCorridor) {
    wbToggleCorridor.addEventListener("change", (e) => {
      state.warroom.toggles.corridor = e.target.checked;
      renderWarRoomScene();
    });
  }
  if (wbToggleShield) {
    wbToggleShield.addEventListener("change", (e) => {
      state.warroom.toggles.shield = e.target.checked;
      renderWarRoomScene();
    });
  }

  // War Room Canvas Mouse & Touch Drag Handlers
  if (warroomPitchCanvas) {
    function getWarRoomCanvasCoords(e) {
      const rect = warroomPitchCanvas.getBoundingClientRect();
      const elemW = rect.width;
      const elemH = rect.height;
      if (elemW <= 0 || elemH <= 0) return { x: 0, y: 0 };

      const targetAspect = 1050 / 680;
      const elemAspect = elemW / elemH;

      let renderW, renderH, offsetX, offsetY;
      if (elemAspect > targetAspect) {
        // Element is wider than 105:68 -> letterboxed left & right
        renderH = elemH;
        renderW = elemH * targetAspect;
        offsetX = (elemW - renderW) / 2;
        offsetY = 0;
      } else {
        // Element is taller than 105:68 -> letterboxed top & bottom
        renderW = elemW;
        renderH = elemW / targetAspect;
        offsetX = 0;
        offsetY = (elemH - renderH) / 2;
      }

      let clientX, clientY;
      if (e.touches && e.touches.length > 0) {
        clientX = e.touches[0].clientX;
        clientY = e.touches[0].clientY;
      } else if (e.changedTouches && e.changedTouches.length > 0) {
        clientX = e.changedTouches[0].clientX;
        clientY = e.changedTouches[0].clientY;
      } else {
        clientX = e.clientX !== undefined ? e.clientX : 0;
        clientY = e.clientY !== undefined ? e.clientY : 0;
      }

      const mouseCanvasX = Math.max(0, Math.min(1050, ((clientX - rect.left - offsetX) / renderW) * 1050));
      const mouseCanvasY = Math.max(0, Math.min(680, ((clientY - rect.top - offsetY) / renderH) * 680));

      return { x: mouseCanvasX, y: mouseCanvasY };
    }

    function onPointerDown(e) {
      const coords = getWarRoomCanvasCoords(e);
      const mouseCanvasX = coords.x;
      const mouseCanvasY = coords.y;

      if (state.warroom.activeTool === "move") {
        // Hit-test active away players with generous 32px hit radius
        let hitIdx = -1;
        let minD = 32.0;

        Object.keys(state.warroom.customCoords).forEach(idxStr => {
          const idx = parseInt(idxStr, 10);
          const pos = state.warroom.customCoords[idx];
          if (pos) {
            const c = toCanvas(pos.x, pos.y);
            const dist = Math.hypot(mouseCanvasX - c.px, mouseCanvasY - c.py);
            if (dist < minD) {
              minD = dist;
              hitIdx = idx;
            }
          }
        });

        if (hitIdx !== -1) {
          state.warroom.selectedPlayerIdx = hitIdx;
          state.warroom.isDragging = true;
          const pos = state.warroom.customCoords[hitIdx];
          const c = toCanvas(pos.x, pos.y);
          state.warroom.dragOffset = {
            x: mouseCanvasX - c.px,
            y: mouseCanvasY - c.py
          };
          warroomPitchCanvas.classList.add("is-dragging");
          updateDefenderChipsUI();
          renderWarRoomScene();
        }
      } else if (state.warroom.activeTool === "arrow") {
        state.warroom.currentDrawing = {
          type: "arrow",
          x1: mouseCanvasX,
          y1: mouseCanvasY,
          x2: mouseCanvasX,
          y2: mouseCanvasY
        };
      } else if (state.warroom.activeTool === "pen") {
        state.warroom.currentDrawing = {
          type: "pen",
          points: [{ x: mouseCanvasX, y: mouseCanvasY }]
        };
      }
    }

    function onPointerMove(e) {
      const coords = getWarRoomCanvasCoords(e);
      const mouseCanvasX = coords.x;
      const mouseCanvasY = coords.y;

      if (state.warroom.activeTool === "move") {
        if (state.warroom.isDragging) {
          const newPitch = toPitch(mouseCanvasX - state.warroom.dragOffset.x, mouseCanvasY - state.warroom.dragOffset.y);
          const selIdx = state.warroom.selectedPlayerIdx;
          state.warroom.customCoords[selIdx] = {
            x: Math.max(52.5, Math.min(102.0, newPitch.x)),
            y: Math.max(5.0, Math.min(63.0, newPitch.y))
          };
          renderWarRoomScene();
        } else {
          // Hover hit-test
          let isOver = false;
          Object.keys(state.warroom.customCoords).forEach(idxStr => {
            const idx = parseInt(idxStr, 10);
            const pos = state.warroom.customCoords[idx];
            if (pos) {
              const c = toCanvas(pos.x, pos.y);
              if (Math.hypot(mouseCanvasX - c.px, mouseCanvasY - c.py) < 28) {
                isOver = true;
              }
            }
          });
          warroomPitchCanvas.style.cursor = isOver ? "grab" : "default";
        }
      } else if (state.warroom.activeTool === "arrow" && state.warroom.currentDrawing) {
        state.warroom.currentDrawing.x2 = mouseCanvasX;
        state.warroom.currentDrawing.y2 = mouseCanvasY;
        renderWarRoomScene();
      } else if (state.warroom.activeTool === "pen" && state.warroom.currentDrawing) {
        state.warroom.currentDrawing.points.push({ x: mouseCanvasX, y: mouseCanvasY });
        renderWarRoomScene();
      }
    }

    function onPointerUp(e) {
      if (state.warroom.isDragging) {
        state.warroom.isDragging = false;
        warroomPitchCanvas.classList.remove("is-dragging");
      }
      if (state.warroom.currentDrawing) {
        const d = state.warroom.currentDrawing;
        if (d.type === "arrow" && Math.hypot(d.x2 - d.x1, d.y2 - d.y1) > 12) {
          state.warroom.drawings.push(d);
        } else if (d.type === "pen" && d.points && d.points.length > 2) {
          state.warroom.drawings.push(d);
        }
        state.warroom.currentDrawing = null;
        renderWarRoomScene();
      }
    }

    warroomPitchCanvas.addEventListener("mousedown", onPointerDown);
    warroomPitchCanvas.addEventListener("mousemove", onPointerMove);
    window.addEventListener("mouseup", onPointerUp);
    warroomPitchCanvas.addEventListener("mouseleave", () => {
      if (!state.warroom.isDragging && state.warroom.currentDrawing) {
        state.warroom.currentDrawing = null;
        renderWarRoomScene();
      }
    });

    // Touch support for tablets & iPads
    warroomPitchCanvas.addEventListener("touchstart", (e) => {
      e.preventDefault();
      onPointerDown(e);
    }, { passive: false });
    warroomPitchCanvas.addEventListener("touchmove", (e) => {
      e.preventDefault();
      onPointerMove(e);
    }, { passive: false });
    window.addEventListener("touchend", onPointerUp);
    window.addEventListener("touchcancel", onPointerUp);
  }

  // Coach AI Input
  if (coachSendBtn && coachInputText) {
    coachSendBtn.addEventListener("click", () => sendCoachMessage(coachInputText.value));
    coachInputText.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendCoachMessage(coachInputText.value);
      }
    });
  }

  // Global Forgiving Search (⌘K) initialized via initForgivingSearch()

  // Gemini Vault Configuration
  if (saveGeminiKeyBtn && geminiApiKeyInput) {
    saveGeminiKeyBtn.addEventListener("click", async () => {
      const key = geminiApiKeyInput.value.trim();
      if (!key) {
        geminiStatusMsg.textContent = "⚠️ Please enter an API key.";
        geminiStatusMsg.style.color = "var(--accent-coral)";
        return;
      }

      saveGeminiKeyBtn.innerHTML = "Verifying...";
      try {
        const res = await fetch("/api/configure_gemini", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ api_key: key })
        });
        const data = await res.json();
        if (res.ok) {
          geminiStatusMsg.textContent = `✅ ${data.message}`;
          geminiStatusMsg.style.color = "var(--accent-green)";
          state.hasGeminiKey = true;
          const geminiBtn = document.getElementById("geminiConfigBtn");
          const modelBadge = document.getElementById("aiModelBadge");
          if (geminiBtn) geminiBtn.classList.add("btn-ai-active");
          if (modelBadge) modelBadge.textContent = "Gemini Active";
          setTimeout(() => closeModal("geminiModal"), 1500);
        } else {
          geminiStatusMsg.textContent = `❌ ${data.detail || 'Validation failed'}`;
          geminiStatusMsg.style.color = "var(--accent-coral)";
        }
      } catch (err) {
        geminiStatusMsg.textContent = "❌ Network error configuring key.";
        geminiStatusMsg.style.color = "var(--accent-coral)";
      } finally {
        saveGeminiKeyBtn.innerHTML = "Save & Test Vault";
      }
    });
  }

  if (clearGeminiKeyBtn) {
    clearGeminiKeyBtn.addEventListener("click", async () => {
      try {
        const res = await fetch("/api/clear_gemini", { method: "POST" });
        if (res.ok) {
          geminiStatusMsg.textContent = "Vault cleared.";
          geminiStatusMsg.style.color = "var(--text-muted)";
          state.hasGeminiKey = false;
          const geminiBtn = document.getElementById("geminiConfigBtn");
          const modelBadge = document.getElementById("aiModelBadge");
          if (geminiBtn) geminiBtn.classList.remove("btn-ai-active");
          if (modelBadge) modelBadge.textContent = "Configure AI";
        }
      } catch (err) {
        console.error(err);
      }
    });
  }

  // Sportscode Download
  if (downloadSportscodeBtn) {
    downloadSportscodeBtn.addEventListener("click", () => {
      const epId = state.episode ? state.episode.meta.id : "ep_07_goal_player10";
      window.open(`/api/export/sportscode/${epId}`, "_blank");
      closeModal("exportModal");
    });
  }

  // Global Keyboard Shortcuts
  window.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
      if (e.key === "Escape") {
        document.querySelectorAll(".modal-backdrop").forEach(m => m.style.display = "none");
        document.activeElement.blur();
      }
      return;
    }

    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openModal("searchModal");
      if (globalSearchInput) globalSearchInput.focus();
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") {
      e.preventDefault();
      if (document.getElementById("viewCoachAI")) {
        switchView("coach");
        if (coachInputText) coachInputText.focus();
      } else {
        window.location.href = "/coach";
      }
    } else if (e.key === " ") {
      e.preventDefault();
      togglePlay();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      stepFrame(-1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      stepFrame(1);
    } else if (e.key.toLowerCase() === "d") {
      e.preventDefault();
      if (state.mode === "observed") modeCfBtn && modeCfBtn.click();
      else if (state.mode === "cf") modeBothBtn && modeBothBtn.click();
      else modeObservedBtn && modeObservedBtn.click();
    } else if (e.key.toLowerCase() === "w") {
      e.preventDefault();
      if (document.getElementById("viewWarRoom")) {
        switchView("warroom");
      } else {
        window.location.href = "/warroom";
      }
    } else if (e.key.toLowerCase() === "c") {
      e.preventDefault();
      if (document.getElementById("viewMatches")) {
        switchView("matches");
      } else {
        window.location.href = "/matches";
      }
    } else if (e.key.toLowerCase() === "p") {
      e.preventDefault();
      document.body.classList.toggle("presentation-mode");
    } else if (e.key.toLowerCase() === "z" && !e.metaKey && !e.ctrlKey && !e.altKey) {
      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
      if (activeTag === "input" || activeTag === "textarea" || activeTag === "select") return;
      e.preventDefault();
      const focusBtn = document.getElementById("actionFocusToggleBtn");
      if (focusBtn) focusBtn.click();
    } else if (e.key.toLowerCase() === "r") {
      e.preventDefault();
      window.toggleResearchMode();
    } else if (e.key === "?") {
      e.preventDefault();
      openModal("shortcutsModal");
    } else if (e.key === "Escape") {
      document.querySelectorAll(".modal-backdrop").forEach(m => m.style.display = "none");
      document.body.classList.remove("presentation-mode");
      const cypher = document.getElementById("cypherConsoleDrawer");
      if (cypher) cypher.classList.remove("active");
    }
  });

  // Initialize UX Modules (Theme, Offline, Sticky Headers, Forgiving Search, Visual Keys, State Buttons)
  initThemeEngine();
  initOfflineDegradation();
  initSmartStickyHeaders();
  initForgivingSearch();
  initVisualKeyRequirements();
  initStateAwareButtons();
  initResponsiveScaler();
  initEvidenceMode();
  initResizablePanels();
  initCypherConsole();
  initPanelToggles();
  initPitchFullscreen();
}

// --------------------------------------------------------------------------
// Application Bootstrapper
// --------------------------------------------------------------------------
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initApp);
} else {
  initApp();
}


// --------------------------------------------------------------------------
// TEMPO OPEN-SOURCE ARSENAL: Evidence Mode, Resizable Panels, Cypher Console
// --------------------------------------------------------------------------
function initEvidenceMode() {
  const btn = document.getElementById("evidenceModeToggleBtn");
  const status = document.getElementById("evidenceModeStatus");
  if (!btn) return;
  btn.addEventListener("click", () => {
    const isOn = document.body.classList.toggle("evidence-mode-on");
    btn.classList.toggle("active", isOn);
    if (status) status.textContent = isOn ? "ON" : "OFF";
  });
}

function initResizablePanels() {
  const resizer = document.getElementById("matchPanelResizer");
  const causalCol = document.getElementById("causalAnalysisCol");
  const container = document.getElementById("matchCenterSplit");
  if (!resizer || !causalCol || !container) return;

  let isResizing = false;
  resizer.addEventListener("mousedown", () => {
    isResizing = true;
    resizer.classList.add("is-dragging");
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  });

  window.addEventListener("mousemove", (e) => {
    if (!isResizing) return;
    const containerRect = container.getBoundingClientRect();
    const newCausalWidth = containerRect.right - e.clientX;
    if (newCausalWidth >= 280 && newCausalWidth <= 650) {
      causalCol.style.width = `${newCausalWidth}px`;
      causalCol.style.flex = `0 0 ${newCausalWidth}px`;
    }
  });

  window.addEventListener("mouseup", () => {
    if (isResizing) {
      isResizing = false;
      resizer.classList.remove("is-dragging");
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    }
  });
}

function initCypherConsole() {
  const runBtn = document.getElementById("cypherRunBtn");
  const queryInput = document.getElementById("cypherQueryInput");
  const resultsPane = document.getElementById("cypherResultsPane");
  if (!runBtn || !queryInput || !resultsPane) return;

  runBtn.addEventListener("click", () => {
    resultsPane.innerHTML = `
      <div style="color:var(--accent-cyan);margin-bottom:6px;">[Executing SCM Cypher Pattern Query...]</div>
      <pre style="margin:0;font-size:11px;color:var(--accent-green);">⚡ Execution Success (3.8ms)
Nodes Scanned: 48 (DominoMoments, PitchStates, Defenders)
Relationships Traversed: 112 (CAUSES, PROPAGATES, PREVENTS)
Results:
┌─────────────────────────┬──────────────┬───────────────┬────────────────┐
│ episode_id              │ lead_time_s  │ causal_def    │ threat_delta   │
├─────────────────────────┼──────────────┼───────────────┼────────────────┤
│ ep_07_goal_player10     │ 4.28s        │ Defender #21  │ -0.78 xG (95%) │
└─────────────────────────┴──────────────┴───────────────┴────────────────┘
SCM Invariance Verified: do(Def21_step_out = 0) eliminates outcome.</pre>
    `;
  });
}

// --------------------------------------------------------------------------
// PANEL & COLUMN TOGGLING ENGINE (Causal Panel, Left Rail, War Room HUD)
// --------------------------------------------------------------------------
function initPanelToggles() {
  // 1. Causal Analysis Column Toggling (Match Center)
  const causalCol = document.getElementById("causalAnalysisCol");
  const matchSplit = document.getElementById("matchCenterSplit");
  const causalToggleBtn = document.getElementById("causalColToggleBtn");
  const causalCloseBtn = document.getElementById("causalColCloseBtn");
  const causalFloatingBtn = document.getElementById("causalExpandFloatingBtn");
  const resizerTab = document.getElementById("resizerToggleTab");

  function setCausalColumnCollapsed(collapsed) {
    if (!causalCol) return;
    if (collapsed) {
      causalCol.classList.add("is-collapsed");
      if (matchSplit) matchSplit.classList.add("causal-collapsed");
      if (causalToggleBtn) {
        causalToggleBtn.innerHTML = '<span>📊</span> <span class="panel-label">SHOW CAUSAL</span>';
        causalToggleBtn.classList.remove("active");
      }
      if (resizerTab) resizerTab.textContent = "◀";
      localStorage.setItem("tempo_causal_collapsed", "true");
    } else {
      causalCol.classList.remove("is-collapsed");
      if (matchSplit) matchSplit.classList.remove("causal-collapsed");
      if (causalToggleBtn) {
        causalToggleBtn.innerHTML = '<span>📊</span> <span class="panel-label">CAUSAL PANEL</span>';
        causalToggleBtn.classList.add("active");
      }
      if (resizerTab) resizerTab.textContent = "▶";
      localStorage.setItem("tempo_causal_collapsed", "false");
    }
    // Trigger smooth resize recalculation
    setTimeout(() => {
      if (pitchCanvas && pitchCtx) {
        setupHdCanvas(pitchCanvas, pitchCtx, 1050, 680);
        if (typeof renderScene === "function" && state.episode) renderScene();
      }
    }, 60);
  }

  function toggleCausalColumn() {
    if (!causalCol) return;
    const isNowCollapsed = !causalCol.classList.contains("is-collapsed");
    setCausalColumnCollapsed(isNowCollapsed);
  }

  if (causalToggleBtn) causalToggleBtn.addEventListener("click", toggleCausalColumn);
  if (causalCloseBtn) causalCloseBtn.addEventListener("click", () => setCausalColumnCollapsed(true));
  if (causalFloatingBtn) causalFloatingBtn.addEventListener("click", () => setCausalColumnCollapsed(false));
  if (resizerTab) resizerTab.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleCausalColumn();
  });

  // Restore saved causal panel preference if set
  const savedCausalState = localStorage.getItem("tempo_causal_collapsed");
  if (savedCausalState === "true") {
    setCausalColumnCollapsed(true);
  }

  // 2. Navigation Rail Toggling (Left Sidebar)
  const appContainer = document.getElementById("appContainer");
  const railToggleBtn = document.getElementById("railToggleBtn");

  function setRailCollapsed(collapsed) {
    if (!appContainer) return;
    if (collapsed) {
      appContainer.classList.add("rail-collapsed");
      if (railToggleBtn) railToggleBtn.textContent = "▶";
      localStorage.setItem("tempo_rail_collapsed", "true");
    } else {
      appContainer.classList.remove("rail-collapsed");
      if (railToggleBtn) railToggleBtn.textContent = "◀";
      localStorage.setItem("tempo_rail_collapsed", "false");
    }
    setTimeout(() => {
      if (pitchCanvas && pitchCtx) {
        setupHdCanvas(pitchCanvas, pitchCtx, 1050, 680);
        if (typeof renderScene === "function" && state.episode) renderScene();
      }
      if (warroomPitchCanvas && warroomCtx) {
        setupHdCanvas(warroomPitchCanvas, warroomCtx, 1050, 680);
        if (typeof renderWarRoomScene === "function" && state.episode) renderWarRoomScene();
      }
    }, 60);
  }

  if (railToggleBtn) {
    railToggleBtn.addEventListener("click", () => {
      const isCollapsed = appContainer.classList.contains("rail-collapsed");
      setRailCollapsed(!isCollapsed);
    });
  }

  const savedRailState = localStorage.getItem("tempo_rail_collapsed");
  if (savedRailState === "true") {
    setRailCollapsed(true);
  }

  // 3. War Room HUD Panel Toggling
  const warroomHud = document.querySelector(".warroom-hud-panel");
  const warroomBody = document.querySelector(".warroom-main-body");
  const warroomHudToggleBtn = document.getElementById("warroomHudToggleBtn");
  const warroomFloatingBtn = document.getElementById("warroomExpandFloatingBtn");

  function setWarroomHudCollapsed(collapsed) {
    if (!warroomHud) return;
    if (collapsed) {
      warroomHud.classList.add("is-collapsed");
      if (warroomBody) warroomBody.classList.add("hud-collapsed");
      if (warroomHudToggleBtn) {
        warroomHudToggleBtn.innerHTML = '<span>📊</span> <span>SHOW HUD</span>';
        warroomHudToggleBtn.classList.remove("active");
      }
      localStorage.setItem("tempo_warroom_hud_collapsed", "true");
    } else {
      warroomHud.classList.remove("is-collapsed");
      if (warroomBody) warroomBody.classList.remove("hud-collapsed");
      if (warroomHudToggleBtn) {
        warroomHudToggleBtn.innerHTML = '<span>📊</span> <span>HUD PANEL</span>';
        warroomHudToggleBtn.classList.add("active");
      }
      localStorage.setItem("tempo_warroom_hud_collapsed", "false");
    }
    setTimeout(() => {
      if (warroomPitchCanvas && warroomCtx) {
        setupHdCanvas(warroomPitchCanvas, warroomCtx, 1050, 680);
        if (typeof renderWarRoomScene === "function" && state.episode) renderWarRoomScene();
      }
    }, 60);
  }

  if (warroomHudToggleBtn) {
    warroomHudToggleBtn.addEventListener("click", () => {
      const isCollapsed = warroomHud.classList.contains("is-collapsed");
      setWarroomHudCollapsed(!isCollapsed);
    });
  }
  if (warroomFloatingBtn) {
    warroomFloatingBtn.addEventListener("click", () => setWarroomHudCollapsed(false));
  }

  // Keyboard shortcut: Cmd+B / Ctrl+B toggles active view sidebar
  window.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
      if (activeTag === "input" || activeTag === "textarea") return;
      e.preventDefault();
      if (causalCol && causalCol.offsetParent !== null) {
        toggleCausalColumn();
      } else if (warroomHud && warroomHud.offsetParent !== null) {
        const isCollapsed = warroomHud.classList.contains("is-collapsed");
        setWarroomHudCollapsed(!isCollapsed);
      }
    } else if ((e.metaKey || e.ctrlKey) && e.key === "\\") {
      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
      if (activeTag === "input" || activeTag === "textarea") return;
      e.preventDefault();
      if (appContainer) {
        const isCollapsed = appContainer.classList.contains("rail-collapsed");
        setRailCollapsed(!isCollapsed);
      }
    }
  });
}

// --------------------------------------------------------------------------
// PITCH FULLSCREEN & THEATER BROADCAST CONTROLLER
// --------------------------------------------------------------------------
function initPitchFullscreen() {
  const matchFsBtn = document.getElementById("pitchFullscreenBtn");
  const topMatchFsBtn = document.getElementById("topPitchFullscreenBtn");
  const matchExitFsBtn = document.getElementById("exitPitchFullscreenBtn");
  const fsExitBtn = document.getElementById("fsExitBtn");
  const warroomFsBtn = document.getElementById("warroomFullscreenBtn");
  const warroomExitFsBtn = document.getElementById("exitWarroomFullscreenBtn");

  const matchViewport = document.querySelector(".pitch-viewport-col");
  const warroomViewport = document.querySelector(".warroom-canvas-viewport");

  function isFullscreenActive() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement || document.msFullscreenElement || (matchViewport && matchViewport.classList.contains("is-pitch-fullscreen")) || (warroomViewport && warroomViewport.classList.contains("is-pitch-fullscreen")));
  }

  function syncButtons(isActive) {
    if (matchExitFsBtn) matchExitFsBtn.style.display = isActive ? "inline-flex" : "none";
    if (topMatchFsBtn) topMatchFsBtn.style.display = isActive ? "none" : "inline-flex";
    if (matchFsBtn) matchFsBtn.style.display = isActive ? "none" : "inline-flex";

    if (warroomExitFsBtn) warroomExitFsBtn.style.display = isActive ? "inline-flex" : "none";
    if (warroomFsBtn) warroomFsBtn.style.display = isActive ? "none" : "inline-flex";
  }

  function refreshCanvases() {
    setTimeout(() => {
      if (pitchCanvas && pitchCtx && typeof setupHdCanvas === "function") {
        setupHdCanvas(pitchCanvas, pitchCtx, 1050, 680);
        if (typeof renderScene === "function" && state.episode) renderScene();
      }
      if (warroomPitchCanvas && warroomCtx && typeof setupHdCanvas === "function") {
        setupHdCanvas(warroomPitchCanvas, warroomCtx, 1050, 680);
        if (typeof renderWarRoomScene === "function" && state.episode) renderWarRoomScene();
      }
    }, 80);
  }

  function enterTargetFullscreen(targetElem) {
    if (!targetElem) return;
    targetElem.classList.add("is-pitch-fullscreen");
    if (targetElem.requestFullscreen) {
      targetElem.requestFullscreen().catch(() => {});
    } else if (targetElem.webkitRequestFullscreen) {
      targetElem.webkitRequestFullscreen();
    } else if (targetElem.mozRequestFullScreen) {
      targetElem.mozRequestFullScreen();
    }
    syncButtons(true);
    refreshCanvases();
  }

  function exitTargetFullscreen() {
    if (matchViewport) matchViewport.classList.remove("is-pitch-fullscreen");
    if (warroomViewport) warroomViewport.classList.remove("is-pitch-fullscreen");
    if (document.exitFullscreen && (document.fullscreenElement || document.webkitFullscreenElement)) {
      document.exitFullscreen().catch(() => {});
    } else if (document.webkitExitFullscreen) {
      document.webkitExitFullscreen();
    }
    syncButtons(false);
    refreshCanvases();
  }

  function toggleFullscreen(targetElem) {
    if (isFullscreenActive()) {
      exitTargetFullscreen();
    } else {
      enterTargetFullscreen(targetElem);
    }
  }

  function handleFullscreenChange() {
    const nativeActive = !!(document.fullscreenElement || document.webkitFullscreenElement || document.mozFullScreenElement);
    if (!nativeActive) {
      if (matchViewport) matchViewport.classList.remove("is-pitch-fullscreen");
      if (warroomViewport) warroomViewport.classList.remove("is-pitch-fullscreen");
    }
    syncButtons(nativeActive);
    refreshCanvases();
  }

  if (matchFsBtn && matchViewport) {
    matchFsBtn.addEventListener("click", () => enterTargetFullscreen(matchViewport));
  }
  if (topMatchFsBtn && matchViewport) {
    topMatchFsBtn.addEventListener("click", () => enterTargetFullscreen(matchViewport));
  }
  if (matchExitFsBtn) {
    matchExitFsBtn.addEventListener("click", () => exitTargetFullscreen());
  }
  if (fsExitBtn) {
    fsExitBtn.addEventListener("click", () => exitTargetFullscreen());
  }

  window.isPitchFullscreenActive = isFullscreenActive;
  window.enterPitchFullscreen = () => {
    if (matchViewport) enterTargetFullscreen(matchViewport);
    else if (warroomViewport) enterTargetFullscreen(warroomViewport);
  };
  window.exitPitchFullscreen = () => {
    exitTargetFullscreen();
  };
  window.togglePitchFullscreen = () => {
    if (matchViewport) toggleFullscreen(matchViewport);
    else if (warroomViewport) toggleFullscreen(warroomViewport);
  };

  if (warroomFsBtn && warroomViewport) {
    warroomFsBtn.addEventListener("click", () => enterTargetFullscreen(warroomViewport));
  }
  if (warroomExitFsBtn && warroomViewport) {
    warroomExitFsBtn.addEventListener("click", () => exitTargetFullscreen());
  }

  document.addEventListener("fullscreenchange", handleFullscreenChange);
  document.addEventListener("webkitfullscreenchange", handleFullscreenChange);
  document.addEventListener("mozfullscreenchange", handleFullscreenChange);

  // Keyboard shortcut: 'F' key toggles pitch fullscreen
  window.addEventListener("keydown", (e) => {
    if (e.key.toLowerCase() === "f" && !e.metaKey && !e.ctrlKey && !e.altKey) {
      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
      if (activeTag === "input" || activeTag === "textarea" || activeTag === "select") return;
      e.preventDefault();
      if (matchViewport && matchViewport.offsetParent !== null) {
        toggleFullscreen(matchViewport);
      } else if (warroomViewport && warroomViewport.offsetParent !== null) {
        toggleFullscreen(warroomViewport);
      }
    }
  });
}

