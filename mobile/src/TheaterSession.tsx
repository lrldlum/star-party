// Live Party glue: Theater trigger + overlay + shared hook. Parents pass telemetry only.
import { TheaterLiveView, TheaterTrigger } from "./TheaterLiveView";
import { useTheaterMode } from "./useTheaterMode";

export function TheaterSession({
  imageUrl,
  title,
  live = false,
  subs = 0,
  integration = "—",
  showTrigger = true,
  compactTrigger = false,
  calibration = null,
  rigs,
  chat,
  stack,
}: {
  imageUrl: string | null;
  title: string;
  live?: boolean;
  subs?: number;
  integration?: string;
  showTrigger?: boolean;
  compactTrigger?: boolean;
  calibration?: string | null;
  rigs?: { name: string; status?: string; health?: string }[];
  chat?: { id: number | string; name: string; body: string }[];
  stack?: import("./liveCompare").CompareStack | null;
}) {
  const theater = useTheaterMode(true);
  return (
    <>
      {showTrigger ? <TheaterTrigger onPress={theater.enter} compact={compactTrigger} /> : null}
      <TheaterLiveView
        visible={theater.active}
        onClose={theater.exit}
        uri={imageUrl}
        title={title}
        live={live}
        subs={subs}
        integration={integration}
        hudVisible={theater.hudVisible}
        hudPinned={theater.hudPinned}
        onActivity={theater.wake}
        onTogglePin={theater.toggleHudPin}
        calibration={calibration}
        rigs={rigs}
        chat={chat}
        stack={stack}
      />
    </>
  );
}
