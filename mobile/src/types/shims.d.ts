declare module "react-dom/client" {
  export function createRoot(container: Element | DocumentFragment): { render(children: unknown): void; unmount(): void };
}

declare module "jsdom" {
  export class JSDOM {
    constructor(html?: string, options?: { url?: string; pretendToBeVisual?: boolean });
    window: Window & typeof globalThis;
  }
}
