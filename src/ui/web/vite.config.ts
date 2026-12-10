import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The page is served on 127.0.0.1 only; /api goes to the local read API that scripts/ui.sh starts.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5174,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8765" },
    // The Docs page bundles the README and docs/ from the repository root.
    fs: { allow: ["../../.."] },
  },
});
