import { cloneElement, isValidElement, type ReactElement, type ReactNode } from "react";

export function usePathname() {
  const path = (globalThis as { __STARPARTY_PHONE_PATH?: string }).__STARPARTY_PHONE_PATH;
  return path || "/party/1";
}

export function useRouter() {
  return { push() {}, replace() {}, back() {} };
}

export function useLocalSearchParams() {
  return { id: "1" };
}

export function useFocusEffect() {}

export function useNavigation() {
  return {};
}

export function Link({ href, children, asChild, ...rest }: { href: string; children?: ReactNode; asChild?: boolean; className?: string }) {
  if (asChild && isValidElement(children)) {
    return cloneElement(children as ReactElement<{ href?: string }>, { href });
  }
  return <a href={href} {...rest}>{children}</a>;
}
