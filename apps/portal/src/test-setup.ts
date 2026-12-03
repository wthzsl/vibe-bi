import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// findBy* 默认 1s：低配/高负载机器上登录、目录渲染会假超时，统一放宽
configure({ asyncUtilTimeout: 15000 });

// antd 依赖 matchMedia / ResizeObserver，jsdom 未实现
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  }),
});

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

globalThis.ResizeObserver = ResizeObserverStub;

// jsdom 无 canvas 2d 上下文：让渲染器走图表降级分支，避免 ECharts 报错
HTMLCanvasElement.prototype.getContext = () => null;
