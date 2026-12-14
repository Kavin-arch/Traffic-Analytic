import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#080b12",
        panel: "#101621",
        line: "#202b3a",
        muted: "#8995a8",
        accent: "#66e3b4",
      },
    },
  },
  plugins: [],
};

export default config;
