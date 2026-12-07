/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Theme colours are CSS variables (light/dark). Tailwind cannot add transparency to a variable on
        // its own, so classes like bg-brand-accent/10 produced no CSS; color-mix makes them work.
        brand: Object.fromEntries(
          ["bg", "card", "card-alt", "accent", "accent-hover", "accent-text", "link", "link-hover", "link-solid", "headline", "body",
           "border", "subtle", "subtle-hover", "muted", "surface", "spot-red", "spot-green", "spot-blue", "spot-yellow"].map((name) => [
            name,
            ({ opacityValue }) =>
              opacityValue === undefined || opacityValue === "1"
                ? `var(--color-${name})`
                : `color-mix(in srgb, var(--color-${name}) calc(${opacityValue} * 100%), transparent)`,
          ])
        ),
      },
      boxShadow: {
        card: "var(--color-card-shadow)",
        "card-hover": "var(--color-card-shadow-hover)",
      },
      // Crisper corners, closer to zoho.com's cards and buttons than Tailwind's default rounding.
      borderRadius: {
        lg: "6px",
        xl: "8px",
        "2xl": "10px",
        "3xl": "14px",
      },
    },
  },
  plugins: [],
};
