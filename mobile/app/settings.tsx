import { isDesktopHostShell } from "../src/hosting";
import PhoneSettings from "../src/PhoneSettings";
import { StarboardSettings } from "../src/Starboard";

function starboardDesktop() {
  if (!isDesktopHostShell()) return false;
  try {
    const meta = document.querySelector('meta[name="starparty-desktop"]');
    return meta?.getAttribute("content") === "desktop";
  } catch {
    return false;
  }
}

export default function Settings() {
  return starboardDesktop() ? <StarboardSettings /> : <PhoneSettings />;
}
