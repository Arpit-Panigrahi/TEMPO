# Design System: Machine Football × Obsidian Slate

<!-- impeccable:design-schema 1 -->

## Visual World

**Machine Football × Obsidian Slate (Executive & Tactical Film Room Mode)**
A surgical, high-contrast athletic operating system designed for Premier League & Champions League film rooms. Inspired by Machine Football (`machinefootball.ai`), it marries pitch-black stadium night darkness (`#000000`), dark olive-tinted charcoal container surfaces (`#0D0F0C`), crisp olive architectural strokes (`#363B32`), and electric Neon Turf Green telemetry highlights (`#C9F0B1`).

## Palette & Surface Hierarchy

```css
:root {
  /* Surfaces: Pitch Black & Olive Charcoal */
  --bg-root: #000000;
  --bg-panel: #0D0F0C;
  --bg-surface: #0D0F0C;
  --bg-surface-elevated: #141813;
  --bg-surface-hover: #1A2019;
  --bg-surface-active: #232B21;

  /* Defined Borders (Crisp dark olive edges) */
  --border-subtle: #232A21;
  --border: #363B32;
  --border-strong: #454E41;
  --border-focus: #C9F0B1;

  /* High-Contrast Machine Football Tactical Tokens */
  --accent-green: #C9F0B1;
  --accent-neon-green: #C9F0B1;
  --accent-pitch: #147612;
  --accent-crimson: #FF3B30;
  --accent-cyan: #64D2FF;
  --accent-gold: #FFD60A;

  /* Turf & Ball */
  --pitch-grass-dark: #08100A;
  --pitch-grass-light: #0E1C12;
  --ball-color: #FFFFFF;

  /* Typography */
  --font-ui: 'DM Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  --font-headline: 'Outfit', 'Geist', sans-serif;
  --font-mono: 'Roboto Mono', 'JetBrains Mono', monospace;
  --text-primary: #FFFFFF;
  --text-secondary: #999999;
  --text-muted: #545B50;
}
```

## Anti-Pattern Bans (Impeccable Strict Rules)

1. **No Hairline Border + Wide Diffuse Shadow Pairs (`gpt-thin-border-wide-shadow`):**
   - *Ban:* `border: 1px solid rgba(...)` paired with `box-shadow: 0 20px 50px ...` or `0 0 30px ...`.
   - *Rule:* Commit to a clean, crisp architectural edge (`border: 1px solid var(--border)` with tight elevation `box-shadow: 0 4px 12px rgba(0, 0, 0, 0.4)`), OR a pure borderless elevation. Never both.
2. **No Status-Chip Soup:**
   - Eliminate rows of 4+ meaningless pill badges. A badge must carry high-value tactical state (e.g. `● OFFSIDE (-1.4m)` or `HIGH ●`), never trivial metadata.
3. **No Cards-in-Cards Recursion:**
   - Use clean rule lines, key-value grids, or spatial indentation instead of nesting boxes inside boxes inside boxes.
4. **No Generic Vague Copy:**
   - Replace "Unlock insights" with exact tactical directives: "Anchor the line. Do not jump until midfield support arrives."

## Typography & Hierarchy (Executive Mode)

- **KPI / Metric Callouts:** Extra-large, high-contrast monospace figures (24px–32px `font-weight: 800`), e.g. `3.8m`, `-95%`, `0.74 xG`.
- **Labels:** Crisp, uppercase 10px–11px mono (`letter-spacing: 0.5px`, `font-weight: 700`).
- **Section Headers:** 14px–16px bold (`letter-spacing: -0.2px`).

## Layout Rhythm & Spacing

- Generous, balanced card padding (16px–20px) preventing visual claustrophobia.
- Clear structural division between pitch visualization (left 65%) and causal telemetry (right 35%).
- Zero overlapping labels or floating widgets obscuring pitch play lines.
