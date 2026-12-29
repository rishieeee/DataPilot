/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#F6F4EF",
        parchment: "#EDEAE2",
        sheet: "#FFFFFF",
        ink: "#141619",
        slateInk: "#525866",
        mutedInk: "#767C88",
        rule: "#D8D3C8",
        ruleStrong: "#B8B0A0",
        codeWell: "#181A1F",
        codeInk: "#F3EFE6",
        emeraldSig: "#0E7C5B",
        emeraldWash: "#E7F5EF",
        vermilion: "#C83E2B",
        vermilionWash: "#FCECE9",
        ochre: "#B4690E",
        ochreWash: "#FDF4E3",
        cobalt: "#2557A7",
        cobaltWash: "#EAF0FB",
      },
      fontFamily: {
        serif: ['"Newsreader"', "Georgia", "serif"],
        sans: ['"IBM Plex Sans"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
