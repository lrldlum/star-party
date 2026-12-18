import { cloneElement, isValidElement, useEffect, type ReactElement, type ReactNode } from "react";

export function usePathname() {
  const path = (globalThis as { __STARPARTY_PHONE_PATH?: string }).__STARPARTY_PHONE_PATH;
  return path || "/party/1";
}

export function useRouter() {
  return { push() {}, replace() {}, back() {} };
}

export function useFocusEffect(effect: () => void | (() => void)) {
  useEffect(() => effect(), [effect]);
}

export function useLocalSearchParams() {
  return { id: "1" };
}

export function useNavigation() {
  return { setOptions() {} };
}

export function Stack({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}
Stack.Screen = function Screen() { return null; };

export function Link({ href, children, asChild, ...rest }: { href: string; children?: ReactNode; asChild?: boolean; className?: string }) {
  if (asChild && isValidElement(children)) {
    return cloneElement(children as ReactElement<{ href?: string }>, { href });
  }
  return <a href={href} {...rest}>{children}</a>;
}
