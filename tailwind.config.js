/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: "class",
  content: [
    "./app/static/**/*.html",
    "./app/static/**/*.js",
    "./references/workstation/**/*.html"
  ],
  theme: {
    extend: {
      colors: {
        "inverse-on-surface": "#2d3137",
        "on-tertiary": "#670021",
        "on-secondary-fixed-variant": "#00497e",
        "on-surface": "#dfe2eb",
        "outline": "#84948b",
        "surface-variant": "#31353c",
        "surface-container-highest": "#31353c",
        "on-secondary": "#003259",
        "tertiary": "#ffd9dc",
        "surface-container-high": "#262a31",
        "surface": "#10141a",
        "surface-tint": "#18e1a7",
        "primary-container": "#16e0a6",
        "on-primary": "#003827",
        "on-error": "#690005",
        "secondary": "#a0caff",
        "on-primary-fixed": "#002115",
        "background": "#10141a",
        "tertiary-fixed": "#ffd9dc",
        "secondary-fixed": "#d2e4ff",
        "tertiary-container": "#ffb1ba",
        "primary-fixed-dim": "#18e1a7",
        "surface-dim": "#10141a",
        "surface-bright": "#353940",
        "secondary-container": "#3694ec",
        "on-surface-variant": "#bacac0",
        "tertiary-fixed-dim": "#ffb2bb",
        "error": "#ffb4ab",
        "on-tertiary-fixed": "#400011",
        "on-secondary-fixed": "#001c37",
        "error-container": "#93000a",
        "on-tertiary-container": "#a2113c",
        "primary-fixed": "#4efec1",
        "inverse-surface": "#dfe2eb",
        "surface-container": "#1c2026",
        "secondary-fixed-dim": "#a0caff",
        "surface-container-low": "#181c22",
        "on-error-container": "#ffdad6",
        "outline-variant": "#3b4a42",
        "on-primary-fixed-variant": "#00513a",
        "on-tertiary-fixed-variant": "#910032",
        "inverse-primary": "#006c4e",
        "on-primary-container": "#005e43",
        "on-secondary-container": "#002b4e",
        "primary": "#4dfdc1",
        "surface-container-lowest": "#0a0e14",
        "on-background": "#dfe2eb"
      },
      borderRadius: {
        DEFAULT: "0.125rem",
        lg: "0.25rem",
        xl: "0.5rem",
        full: "0.75rem"
      },
      spacing: {
        "gutter-desktop": "12px",
        "panel-padding": "12px",
        "space-2xl": "32px",
        "space-xxs": "2px",
        "space-sm": "8px",
        "space-xs": "4px",
        "space-xl": "24px",
        "space-lg": "16px",
        "space-md": "12px",
        "gutter-mobile": "8px"
      },
      fontFamily: {
        "body-sm": ["Manrope", "sans-serif"],
        "body-md": ["Manrope", "sans-serif"],
        "body-lg": ["Manrope", "sans-serif"],
        "label-code-sm": ["JetBrains Mono", "monospace"],
        "label-code-md": ["JetBrains Mono", "monospace"],
        "label-code-lg": ["JetBrains Mono", "monospace"],
        "headline-md": ["Space Grotesk", "sans-serif"],
        "headline-lg": ["Space Grotesk", "sans-serif"],
        "headline-xl": ["Space Grotesk", "sans-serif"]
      },
      fontSize: {
        "body-sm": ["11px", { lineHeight: "16px", fontWeight: "500" }],
        "body-md": ["13px", { lineHeight: "18px", fontWeight: "400" }],
        "body-lg": ["15px", { lineHeight: "22px", fontWeight: "400" }],
        "label-code-sm": ["9px", { lineHeight: "12px", letterSpacing: "0.06em", fontWeight: "600" }],
        "label-code-md": ["11px", { lineHeight: "14px", letterSpacing: "0.04em", fontWeight: "500" }],
        "label-code-lg": ["13px", { lineHeight: "16px", letterSpacing: "0.02em", fontWeight: "500" }],
        "headline-md": ["18px", { lineHeight: "24px", letterSpacing: "-0.01em", fontWeight: "600" }],
        "headline-lg": ["24px", { lineHeight: "32px", letterSpacing: "-0.015em", fontWeight: "600" }],
        "headline-xl": ["32px", { lineHeight: "40px", letterSpacing: "-0.02em", fontWeight: "700" }]
      }
    }
  },
  plugins: []
};
