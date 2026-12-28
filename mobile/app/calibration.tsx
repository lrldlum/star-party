import { PhoneCalibration } from "../src/PhoneCalibration";
import { TabErrorBoundary } from "../src/TabErrorBoundary";

export default function CalibrationScreen() {
  return (
    <TabErrorBoundary name="Calibration">
      <PhoneCalibration />
    </TabErrorBoundary>
  );
}
