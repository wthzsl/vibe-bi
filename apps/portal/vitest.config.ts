import { defineConfig } from "vitest/config";

// 不挂 @vitejs/plugin-react：vitest 2 内置 esbuild 按 tsconfig 的 jsx=react-jsx 转译 TSX，
// 省掉 plugin 与 vitest 自带 vite 5 的类型冲突。
export default defineConfig({
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    globals: true,
    css: false,
    include: ["src/**/*.test.{ts,tsx}"],
    // jsdom 里跑 antd（Modal/Table）的用例在低配/高负载机器上单条可超 10s，
    // 默认 5s 会假超时，这里统一放宽；单个重用例再单独加大
    testTimeout: 120000,
  },
});
