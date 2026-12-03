// ESLint 扁平配置（ESLint 10 + typescript-eslint 8）。
// 目标：把前端代码风格与 React 常见错误变成硬门禁（build 前跑 eslint .）。
import js from "@eslint/js";
import globals from "globals";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import jsxA11y from "eslint-plugin-jsx-a11y";
import prettier from "eslint-config-prettier";

export default tseslint.config(
  { ignores: ["dist/**", "node_modules/**", "coverage/**"] },
  {
    files: ["src/**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommendedTypeChecked, prettier],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: globals.browser,
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    plugins: {
      "react-hooks": reactHooks,
      "react-refresh": reactRefresh,
      "jsx-a11y": jsxA11y,
    },
    rules: {
      // 只锁经典 hooks 正确性（不引入 v7 recommended 的 set-state-in-effect 等说教规则）
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
      "react-refresh/only-export-components": ["warn", { allowConstantExport: true }],
      // a11y 关键项（antd 自渲染 DOM，此处只做兜底提醒）
      "jsx-a11y/alt-text": "warn",
      "jsx-a11y/anchor-is-valid": "warn",
      // 类型感知里对存量最不友好的几条降为“建议”，不阻断构建
      "@typescript-eslint/no-explicit-any": "off",
      "@typescript-eslint/no-unsafe-assignment": "warn",
      "@typescript-eslint/no-unsafe-member-access": "warn",
      "@typescript-eslint/no-unsafe-argument": "warn",
      "@typescript-eslint/no-unsafe-return": "warn",
      "@typescript-eslint/no-misused-promises": "warn",
      "no-console": ["warn", { allow: ["warn", "error"] }],
      eqeqeq: ["error", "smart"],
      // async 但无 await 多为接口一致性需要（如 logout 保持 Promise），降为建议
      "@typescript-eslint/require-await": "warn",
      // UI 护栏：禁止内联十六进制颜色，强制走设计 token（var(--vb-*) / theme/tokens）
      "no-restricted-syntax": [
        "error",
        {
          selector:
            'Literal[typeof="string"][value=/^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/]',
          message: "禁止内联十六进制颜色，请改用设计 token（var(--vb-*) 或 theme/tokens.ts）。",
        },
      ],
    },
  },
  {
    // 测试文件：mock/断言的常见写法不适用这些“说教”型类型规则
    files: ["src/**/*.test.tsx"],
    rules: {
      "@typescript-eslint/no-unnecessary-type-assertion": "off",
      "@typescript-eslint/unbound-method": "off",
      "@typescript-eslint/no-floating-promises": "off",
      "@typescript-eslint/require-await": "off",
    },
  },
);
