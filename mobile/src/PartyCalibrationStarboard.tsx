// Windows Starboard live room: the same party-wide calibration summary as the phone card,
// drawn with the desktop shell's HTML so the Wave 2 concept dashboard stays intact.
import { partyCalibrationView, type PartyCalibration } from "./partyCalibrationModel";

export function PartyCalibrationStarboard({ calibration }: { calibration?: PartyCalibration | null }) {
  const view = partyCalibrationView(calibration);
  if (!view) return null;
  return (
    <section className="sb-party-cal" data-testid="party-calibration">
      <h3>{view.title}</h3>
      {view.banner ? <p className="sb-party-cal-banner" data-testid="party-calibration-banner">{view.banner}</p> : null}
      {view.empty ? <p className="sb-party-cal-empty">{view.empty}</p> : null}
      {view.cameras.map((camera) => (
        <div key={camera.camera} className="sb-party-cal-camera" data-testid={camera.testID}>
          <strong>{camera.camera}</strong>
          {camera.reason ? <p>{camera.reason}</p> : null}
          <div className="sb-party-cal-kinds">
            {camera.kinds.map((kind) => (
              <span key={kind.kind} className={`sb-party-cal-kind sb-party-cal-${kind.tone}`} data-testid={kind.testID}>{kind.text}</span>
            ))}
          </div>
          {camera.lines.map((line) => <p key={line} className="sb-party-cal-line">{line}</p>)}
        </div>
      ))}
    </section>
  );
}
