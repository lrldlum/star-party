# Starboard Phase 2 screenshot evidence

Headless Chromium rendered the Windows web shell using the desktop request
marker. The captures used the real application and an isolated SQLite database
populated through party and authentication endpoints. Target artwork is credited
in the [asset attribution](../visual-assets.md).

| Flow | Design reference | 1,440 px | 390 px | 1,440 px red | 390 px red |
| --- | --- | --- | --- | --- | --- |
| Create | [Approved panel 4](approved-create.png) | [Create](create-1440.png) | [Create](create-390.png) | [Create](create-1440-night.png) | [Create](create-390-night.png) |
| Join | [Approved panel 3](approved-join.png) | [Join](join-1440.png) | [Join](join-390.png) | [Join](join-1440-night.png) | [Join](join-390-night.png) |
| Voting | [Design kit ballot](reference-voting.png) | [Voting](voting-1440.png) | [Voting](voting-390.png) | [Voting](voting-1440-night.png) | [Voting](voting-390-night.png) |

The approved collage covers creation and discovery. The kit's `05_vote.png`
provides the separate ballot reference.

Additional QA captures show the saved-rig [Equipment step](equipment-1440.png),
approximate distance results in [My Region](join-region-1440.png), and active-rig
framing matches in [My Matches](join-matches-1440.png).

Browser verification covered the five-step wizard, saved discovery radius,
reference-rig selection, invite approval, visibility filters, private site
redaction, vote changes, clearing votes on veto, and rejecting votes on a
vetoed candidate. The same-origin host remained reachable when Chromium
reported `navigator.onLine` as false. A failed fetch displayed the offline
state, and recovery refreshed the data.

The checks also covered loading, empty and stale states, one active sidebar
item including Fields, keyboard focus, and horizontal fit at both widths.
The text, muted and primary-button token pairs met 4.5:1 in both themes.
The red captures used reduced-motion emulation and every captured pixel had
zero green and blue channel values.
