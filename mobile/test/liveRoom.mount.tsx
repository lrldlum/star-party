import { createRoot } from "react-dom/client";
import { StarboardNav } from "../src/Starboard";
import { StarboardLive } from "../src/StarboardLive";

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <>
      <StarboardNav />
      <StarboardLive partyId="1" />
    </>,
  );
}
