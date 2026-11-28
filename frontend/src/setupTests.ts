import '@testing-library/jest-dom'

// jsdom does not implement ResizeObserver; Recharts' ResponsiveContainer needs it.
if (!('ResizeObserver' in globalThis)) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
}