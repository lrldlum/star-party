import { useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { api } from "./api";
import { labelsFor, type EcosystemLabels } from "./ecosystems";

export function useEcosystemLabels(): EcosystemLabels & { ecosystemId: string | null; reload: () => void } {
  const [ecosystemId, setEcosystemId] = useState<string | null>(null);
  const load = useCallback((alive: () => boolean = () => true) => {
    api("/api/me").then((me) => {
      if (!alive()) return;
      setEcosystemId(me?.user?.ecosystem_id || me?.onboarding?.ecosystem_id || null);
    }).catch(() => {});
  }, []);
  useFocusEffect(useCallback(() => {
    let live = true;
    load(() => live);
    return () => { live = false; };
  }, [load]));
  return { ...labelsFor(ecosystemId), ecosystemId, reload: load };
}
