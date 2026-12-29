import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 子路径部署时由 VITE_BASE_PATH 注入（如 /vibe-bi/）；默认根路径
const base = process.env.VITE_BASE_PATH || "/";
// 部署脚本 --build-only 先构建到临时目录再原子替换，默认仍输出 dist
const outDir = process.env.PORTAL_DIST_DIR || "dist";

export default defineConfig({
  base: base.endsWith("/") ? base : `${base}/`,
  plugins: [react()],
  server: {
    port: 5173,
  },
  build: {
    outDir,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
          antd: ["antd"],
        },
      },
    },
  },
});
