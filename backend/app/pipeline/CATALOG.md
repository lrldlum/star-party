# Deep-sky catalog

`deep_sky.json.gz` is the offline catalog the party target search uses. Nothing in it is a photograph. When an object has no illustration in the Starboard art set, the app shows a placeholder that says “No preview photo”.

## NGC and IC

OpenNGC, built by Mattia Verga from NASA/IPAC Extragalactic Database and SIMBAD cross-matches.

- Source: <https://github.com/mattiaverga/OpenNGC> (`database_files/NGC.csv`)
- License: [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
- What we store: designation, J2000 RA/Dec, type, constellation, major and minor axis (arcmin), V or B magnitude when OpenNGC has one, common names, and Caldwell numbers that OpenNGC records.

Rebuild with `python backend/tools/build_deep_sky_catalog.py`. That downloads OpenNGC again. The gzip in this directory is the copy the app loads, so search works with no network.

## Other catalogs

These lists are not in OpenNGC. They are taken from CDS/SIMBAD identifier cross-matches (and, for a few objects OpenNGC omits, from the previous SIMBAD snapshot of 21 Nov 2026).

- License: Open Database Licence 1.0. *This research has made use of the SIMBAD database, operated at CDS, Strasbourg, France* (Wenger et al. 2000, A&AS 143, 9).
- Sharpless 2: Sh2-1 through Sh2-313
- Barnard dark nebulae
- Lynds dark nebulae (LDN) and Lynds bright nebulae (LBN), numeric catalog numbers
- van den Bergh reflection nebulae (vdB)
- Melotte and Collinder clusters that SIMBAD cross-identifies under those names (not every historical number has a SIMBAD `Cl Melotte` or `Cl Collinder` identifier)
- Arp peculiar galaxies and Hickson compact groups (HCG 1–100)
- Abell planetary nebulae (all 86, PN A66)
- Abell galaxy clusters with redshift z < 0.04 (the nearby, bright ones), labeled ACO as well as Abell

Named aliases (Elephant's Trunk, Heart, Soul, Pelican, Wizard, Rosette, Squid, Cave, and the others in the builder) are attached to those records so the names resolve to the same coordinates.

Messier 1–110 and Caldwell 1–109 are identifications on the NGC/IC or Sharpless records, plus M40 (Winnecke 4), M45 (the Pleiades), and M102 (NGC 5866) where OpenNGC does not carry the Messier number. Caldwell 9 (Cave), 14 (Double Cluster), 41 (Hyades) and 99 (Coalsack) are on those objects rather than an NGC row.

## Search

Names are matched with spaces, case, hyphens and apostrophes removed. IC 1396, IC1396, ic-1396, Sh2-131 and Elephant's Trunk all resolve. Elephant's Trunk is also IC 1396A, so that search lists both the complex and the trunk.
