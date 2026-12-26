import { useCallback, useEffect, useState } from "react";
import { resolvePlainLanguage, type PlainLanguageRole } from "./plainLanguage";
import { readPlainLanguagePreference, writePlainLanguagePreference } from "./plainLanguageStore";

export function usePlainLanguage(role: PlainLanguageRole) {
  const [stored, setStored] = useState<boolean | null>(() => readPlainLanguagePreference());
  useEffect(() => {
    setStored(readPlainLanguagePreference());
  }, [role]);
  const enabled = resolvePlainLanguage(role, stored);
  const setEnabled = useCallback((on: boolean) => {
    writePlainLanguagePreference(on);
    setStored(on);
  }, []);
  const showToggle = String(role || "").toLowerCase() === "spectator" || stored != null;
  return { enabled, setEnabled, showToggle };
}
