#!/bin/sh
# Rebuild every mockup (design only). Needs: python3, playwright + google-chrome, Pillow. (compute_astro.py needs `pip install ephem`, only to refresh astro.json)
cd "$(dirname "$0")"
for f in "" "--red"; do python3 sky.py $f && python3 bortle.py $f && python3 ctx.py $f; done
python3 shot_sky.py; python3 shot_sky.py _red
python3 overview.py
