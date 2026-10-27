import type { Config } from "tailwindcss";
export default { darkMode: ["class"], content: ["./client/index.html", "./client/src/**/*.{ts,tsx}"], theme: { extend: { fontFamily: { sans: ["DM Sans", "ui-sans-serif"], display: ["Fraunces", "Georgia", "serif"] } } }, plugins: [] } satisfies Config;
