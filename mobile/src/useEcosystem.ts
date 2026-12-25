import { useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { api } from "./api";
import { labelsFor, type EcosystemLabels } from "./ecosystems";

export function useEcosystemLabels(): EcosystemLabels & { ecosystemId: string | null; reload: () => void } {
  const [ecosystemId, setEcosystemId] = useState<string | null>(null);
  const load = useCallback(() => {
    api("/api/me").then((me) => {
      setEcosystemId(me?.user?.ecosystem_id || me?.onboarding?.ecosystem_id || null);
    }).catch(() => {});
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));
  return { ...labelsFor(ecosystemId), ecosystemId, reload: load };
}
