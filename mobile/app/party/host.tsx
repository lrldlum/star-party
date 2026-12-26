import { Link, useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Text } from "react-native";
import { HostReadinessPanel } from "../../src/HostReadinessPanel";
import { isDesktopHostShell } from "../../src/hosting";
import { loadHostReadiness, type HostHardwareReadiness } from "../../src/hostReadiness";

function HostCheck() {
  const router = useRouter();
  const [ready, setReady] = useState<HostHardwareReadiness | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    loadHostReadiness()
      .then((body) => {
        if (!cancelled) setReady(body);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not check this computer.");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="sb-page sb-party-page" data-testid="starboard-host-check">
      <header>
        <h1>I want to be a host</h1>
        <p>Star Party checks this computer, warns if stacking fell back to the CPU, and sets a party-size cap from the hardware.</p>
      </header>
      <section className="sb-party-panel">
        <h2>Host readiness</h2>
        <HostReadinessPanel ready={ready} error={error} />
      </section>
      <footer className="sb-party-actions">
        <Link className="sb-button" href="/party">Back</Link>
        <button className="sb-button sb-primary" type="button" disabled={!ready} onClick={() => router.push("/party/create")}>
          Continue to Create Party
        </button>
      </footer>
    </main>
  );
}

export default function HostCheckScreen() {
  return isDesktopHostShell() ? <HostCheck /> : <Text>Start a party on the computer running Star Party.</Text>;
}
