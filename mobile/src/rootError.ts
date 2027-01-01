export function rootErrorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error.trim()) return error;
  return "Star Party hit a problem while opening.";
}

export function logRootError(error: unknown, info?: { componentStack?: string | null }): void {
  const detail = error instanceof Error ? error.stack || error.message : String(error);
  console.error(`[root] ${detail}\n${info?.componentStack || ""}`);
}

export function rootErrorVisible(message: string): boolean {
  return !!message;
}
