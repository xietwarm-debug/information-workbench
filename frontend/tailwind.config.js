/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "-apple-system", "Segoe UI", "Noto Sans SC", "PingFang SC",
               "Microsoft YaHei", "sans-serif"],
        mono: ["JetBrains Mono", "SFMono-Regular", "Consolas", "monospace"],
        serif: ["Georgia", "Songti SC", "SimSun", "serif"],
      },
      colors: {
        ink: {
          50: "#f7f8f8", 100: "#eeeff0", 200: "#d9dbdd", 300: "#b8bcc0",
          400: "#8d9298", 500: "#6b7076", 600: "#52565b", 700: "#3d4145",
          800: "#282b2e", 900: "#181a1c", 950: "#0e1011",
        },
        accent: { DEFAULT: "#2f6f5e", soft: "#3f8c77", mute: "#e7f0ec" },
        signal: { high: "#b4552d", mid: "#8a6d2f", low: "#4b6b7a" },
      },
      fontSize: { "2xs": ["11px", "15px"], "3xs": ["10px", "14px"] },
    },
  },
  plugins: [],
};
