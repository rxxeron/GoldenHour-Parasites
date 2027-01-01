import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // While we build, Vite serves the pages and passes /api on to the backend. The cookie then works as it does online.
  server: { port: 5173, strictPort: true, proxy: { "/api": "http://127.0.0.1:9000" } },
});
