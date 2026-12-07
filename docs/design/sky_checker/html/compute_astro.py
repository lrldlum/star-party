#!/usr/bin/env python3
"""One-off: precompute fictional-site astronomy (needs `pip install ephem`) -> astro.json. The mockup builders only read the JSON (stdlib only).
Site: 'Dark Site, ME' 45.00 N 69.00 W (fictional). Local time = EST (UTC-5)."""
import ephem, math, datetime, json
LAT,LON=45.00,-69.00
o=ephem.Observer(); o.lat=str(LAT); o.lon=str(LON); o.elevation=150; o.pressure=0
star=ephem.FixedBody(); star._ra='5:35:17'; star._dec='-5:23:28'; star._epoch='2000'   # M42
Z=datetime.timedelta(hours=5)
def loc(x): return (ephem.Date(x).datetime()-Z)
def hhmm(d):
    h=d.hour%12 or 12
    return f"{h}:{d.minute:02d} {'AM' if d.hour<12 else 'PM'}"
out={}
for day in [6,7,8,9,16]:
    base=datetime.datetime(2026,12,day)
    utc=lambda h: ephem.Date(base+datetime.timedelta(hours=h+5))
    o.horizon='0'; o.date=utc(12); sunset=o.next_setting(ephem.Sun()); sunrise=o.next_rising(ephem.Sun(),start=sunset)
    o.horizon='-18'; o.date=utc(12); dusk=o.next_setting(ephem.Sun(),use_center=True); dawn=o.next_rising(ephem.Sun(),start=dusk,use_center=True)
    o.horizon='0'; m=ephem.Moon()
    o.date=dusk; m.compute(o); alt_dusk=math.degrees(m.alt)
    o.date=dusk; mrise=o.next_rising(m); o.date=dusk; mset=o.next_setting(m)
    o.date=utc(24); m.compute(o); illum=m.phase
    o.date=utc(24+6); m.compute(o); illum2=m.phase
    ma=[];sa=[]
    for h in range(18,30):
        o.date=utc(h+0.5); m.compute(o); star.compute(o); ma.append(round(math.degrees(m.alt),1)); sa.append(round(math.degrees(star.alt),1))
    out[f"12-{day}"]=dict(sunset=hhmm(loc(sunset)),dusk=hhmm(loc(dusk)),dawn=hhmm(loc(dawn)),sunrise=hhmm(loc(sunrise)),
      dusk_min=loc(dusk).hour*60+loc(dusk).minute,dawn_min=24*60+loc(dawn).hour*60+loc(dawn).minute,sunset_min=loc(sunset).hour*60+loc(sunset).minute,sunrise_min=24*60+loc(sunrise).hour*60+loc(sunrise).minute,
      dark_h=round((loc(dawn)-loc(dusk)).total_seconds()/3600,2),moon_alt_dusk=round(alt_dusk,1),moon_rise=hhmm(loc(mrise)),moon_set=hhmm(loc(mset)),
      moon_rise_min=(loc(mrise).day-day)*1440+loc(mrise).hour*60+loc(mrise).minute,moon_set_min=(loc(mset).day-day)*1440+loc(mset).hour*60+loc(mset).minute,
      illum=round(illum,1),waxing=illum2>illum,moon_alt=ma,m42_alt=sa)
json.dump(out,open('astro.json','w'),indent=1); print(json.dumps(out)[:1500])
