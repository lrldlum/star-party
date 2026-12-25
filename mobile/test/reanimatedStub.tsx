import { View } from "react-native";

export function useSharedValue<T>(value: T) {
  return { value };
}
export function useAnimatedStyle(factory: () => object) {
  try { return factory(); } catch { return {}; }
}
export function withTiming<T>(value: T) { return value; }
export function withSpring<T>(value: T) { return value; }
export function withDecay<T>(value: T) { return value; }
export function runOnJS(fn: (...args: unknown[]) => unknown) { return fn; }
export function useAnimatedReaction() {}
export const Animated = { View, createAnimatedComponent: (component: unknown) => component };
export default Animated;
