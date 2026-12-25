import type { ReactNode } from "react";

export function GestureHandlerRootView({ children }: { children?: ReactNode }) {
  return children;
}
export const Gesture = { Pan: () => ({}) };
export function GestureDetector({ children }: { children?: ReactNode }) {
  return children;
}
