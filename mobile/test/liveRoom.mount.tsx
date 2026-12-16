import { createRoot } from "react-dom/client";
import { DesktopContentFrame } from "../src/DesktopFrame";
import { StarboardNav } from "../src/Starboard";
import { StarboardLive } from "../src/StarboardLive";

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <>
      <StarboardNav />
      <DesktopContentFrame>
        <StarboardLive partyId="1" />
      </DesktopContentFrame>
    </>,
  );
}
