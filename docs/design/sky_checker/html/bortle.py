#!/usr/bin/env python3
"""Star Party Bortle-on-profile mockups (design only). `python3 bortle.py [--red]` -> bortle_windows/iphone + ctx_windows/ctx_phone html."""
from common import *
EST,MAN,SQM=4,3,20.85
GEAR={'Justin':'ASI2600MC · 600mm Newt','Maya':'ASI533MM · 250mm Newt','Sam':'ASI2600MC · 400mm Newt','Amy':'ASI294MC · 80mm APO','Dev':'ASI585MC · 72mm APO','Eve':'ASI183MM · 130mm APO','Marco':'ASI2600MM · 100mm APO','Jenna':'ASI678MC · 130mm Newt','Rowan':'ASI533MC · 72mm APO','Leo':'ASI294MM · 80mm APO'}
BR={'Justin':(4,'est'),'Maya':(3,'man'),'Sam':(6,'sqm'),'Amy':(2,'est'),'Dev':(5,'est'),'Eve':(7,'est'),'Marco':(4,'sqm'),'Jenna':(8,'man'),'Rowan':(3,'est'),'Leo':(5,'sqm')}
SRC={'est':('Estimated','pin'),'man':('Manual','edit'),'sqm':('SQM measured','gauge')}
def state_vals(st):
    if st=='est': return EST,'Estimated'
    if st=='man': return MAN,'Manual'
    return sqm_to_bortle(SQM),'SQM'
def bcard(st,cap,outer=True):
    n,_=state_vals(st); lab,ico=SRC[st]
    srcchip=f'<span class="src {st}">{ic(ico,2.2)}{lab}</span>'
    if st=='sqm': meas=f'<b>{SQM:.2f}</b> mag/arcsec² · limiting mag {BNELM[n]}'
    else: meas=f'≈ <b>{BTYP[n]:.1f}</b> mag/arcsec² · limiting mag {BNELM[n]}'
    srcl={'est':('pin',f'Estimated from location · Bortle {EST}','Home · Central Maine · 44.91° N 69.63° W'),
          'man':('edit',f'Set by you · Bortle {MAN}',f'Location estimate is Bortle {EST}'),
          'sqm':('gauge',f'Measured · SQM {SQM:.2f} → Bortle {n}',f'Overrides manual B{MAN} and estimate B{EST}')}[st]
    pk=''
    for i in range(1,10):
        cls=f'pk b{i}'
        if st=='man' and i==MAN: cls+=' sel'
        if st in('est','sqm') and i==n: cls+=' sel ghost'
        mk='<s class="mk"></s>' if (i==EST and st!='est') else ''
        if st=='est' and i==EST: mk='<s class="mk"></s>'
        pk+=f'<div class="pkw"><i class="{cls}">{i}</i>{mk}</div>'
    dis=' dis' if st!='man' else ''
    ovnote={'est':'Turn on to set your own.','man':f'Your pick replaces the estimate. <a>Reset to estimate</a>','sqm':'Locked while an SQM reading is saved.'}[st]
    tg='on' if st=='man' else ''
    if st=='sqm':
        fld=f'<div class="fl2 filled"><span class="fv2">{SQM:.2f}</span><span class="un">mag/arcsec²</span><span class="der">→ {bchip(n,"md")}</span></div>'
        sqn=f'Measured Nov 29, 2026 · Unihedron SQM-L · <a>Clear</a>'
    else:
        fld='<div class="fl2"><span class="ph3">e.g. 21.30</span><span class="un">mag/arcsec²</span></div>'
        sqn='A reading takes precedence over everything.'
    capo=f'<div class="bcap">{cap}</div>' if outer else ''
    hl='Sky darkness' if outer else cap
    return f'''<div class="bcw">{capo}<div class="card bcard {st}">
<div class="bh"><span class="lbl" style="margin:0">{hl}</span>{srcchip}</div>
<div class="bmain">{bchip(n,'lg')}<div><div class="bt">Bortle {n}</div><div class="bs">{BNAME[n]}</div></div></div>
<div class="bmeas">{meas}</div>
<div class="bsrc">{ic(srcl[0],2)}<div><b>{srcl[1]}</b><span>{srcl[2]}</span></div></div>
<div class="bsec"><div class="bsh"><span>Manual override</span><span class="tg2 {tg}"></span></div><div class="pick{dis}">{pk}</div><div class="bn">{ovnote}</div></div>
<div class="bsec"><div class="bsh"><span>SQM reading</span><em>optional</em></div>{fld}<div class="bn">{sqn}</div></div>
</div></div>'''
def scale_rows(n_cols=True):
    return ''
def scale_strip(win=True):
    cells=''.join(f'<div class="sc">{bchip(b,"md")}<div class="sq">{("≥ "+format(BSQM[b][0],".2f")) if b==1 else (("< "+format(BSQM[b][1],".2f")) if b==9 else format(BSQM[b][0],".2f")+"–"+format(BSQM[b][1],".2f"))}</div><div class="sd">{BNAME[b]}</div></div>' for b in range(1,10))
    return f'<div class="glass scale"><div class="ch" style="padding:0 0 8px"><div class="lbl">Bortle scale · SQM mapping</div><div class="r" style="font-size:11.5px;color:var(--ink3)">SQM in mag/arcsec² (zenith) · darker sky on the left</div></div><div class="scg">{cells}</div></div>'
BORTLE_CSS="""
.bcard{padding:13px 14px 13px;display:flex;flex-direction:column;gap:9px;height:100%}
.bcw{display:flex;flex-direction:column;gap:7px;min-width:0}
.bcap{font-size:11.5px;font-weight:750;letter-spacing:.08em;text-transform:uppercase;color:var(--ink3);padding:0 2px}
.bh{display:flex;align-items:center;justify-content:space-between}
.src{display:inline-flex;align-items:center;gap:5px;height:24px;padding:0 10px 0 8px;border-radius:12px;font-size:11.5px;font-weight:750;border:1px solid var(--line2);color:var(--ink2);background:rgba(163,180,197,.08)}
.src svg{width:13px;height:13px}.src.man{color:var(--pri);background:var(--pri-bg);border-color:var(--pri-line)}.src.sqm{color:var(--acc);background:var(--acc-bg);border-color:rgba(98,214,190,.35)}
.red .src,.red .src.man,.red .src.sqm{color:#FF0000;background:#140000;border-color:#7A0000}.red .src.man{border-color:#FF0000}.red .src.sqm{background:#FF0000;color:#000;border-color:#FF0000}
.bmain{display:flex;align-items:center;gap:14px}
.bt{font-size:22px;font-weight:780;letter-spacing:-.015em;line-height:26px}.bs{font-size:13px;color:var(--ink2);line-height:17px;margin-top:1px}
.bmeas{font-size:12px;color:var(--ink3);font-weight:550;margin-top:-2px}.bmeas b{color:var(--ink2);font-weight:700}
.bsrc{display:flex;gap:10px;align-items:flex-start;padding:9px 11px;border-radius:12px;background:rgba(255,255,255,.035);border:1px solid var(--line)}
.red .bsrc{background:transparent}
.bsrc svg{width:17px;height:17px;color:var(--ink2);margin-top:1px}.bsrc b{display:block;font-size:13px;font-weight:700;line-height:17px}.bsrc span{display:block;font-size:11.5px;color:var(--ink3);font-weight:550;line-height:15px;margin-top:1px}
.bsec{display:flex;flex-direction:column;gap:7px}
.bsh{display:flex;align-items:center;gap:8px;font-size:13px;font-weight:700}.bsh em{font-style:normal;font-size:11px;color:var(--ink3);font-weight:600}.bsh .tg2{margin-left:auto}
.tg2{width:42px;height:24px;border-radius:12px;background:var(--surf3);border:1px solid var(--line2);position:relative;flex:none}
.tg2::after{content:"";position:absolute;top:2px;left:2px;width:18px;height:18px;border-radius:9px;background:var(--ink2)}
.tg2.on{background:var(--pri);border-color:var(--pri)}.tg2.on::after{left:20px;background:#fff}.red .tg2.on{background:#FF0000}.red .tg2.on::after{background:#000}
.pick{display:flex;gap:4px}.pick.dis{opacity:.5}.red .pick.dis{opacity:1}
.pkw{flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;min-width:0}
.pk{display:grid;place-items:center;width:100%;height:34px;border-radius:9px;font-style:normal;font-size:13px;font-weight:750;color:var(--bc);background:var(--bb);border:1px solid var(--bd)}
.pk.sel{background:var(--bc);color:#0B1520;box-shadow:0 0 0 2px #0B1520,0 0 0 3.5px var(--bc)}
.red .pk.sel{background:#FF0000;color:#000;box-shadow:0 0 0 2px #000,0 0 0 3.5px #FF0000}
.pk.ghost.sel{background:var(--bb);color:var(--bc);box-shadow:none;border:1.5px dashed var(--bc)}.red .pk.ghost.sel{background:#3E0000;color:#FF0000;border-color:#FF0000;box-shadow:none}
.red .pk.b8,.red .pk.b9{--bb:#4A0000;--bc:#FF0000}.red .pk.b9{box-shadow:none}.red .pk.sel.b8,.red .pk.sel.b9,.red .pk.sel{--bc:#000;box-shadow:0 0 0 2px #000,0 0 0 3.5px #FF0000}
.mk{display:block;width:5px;height:5px;border-radius:50%;background:var(--ink2);margin-top:1px}.red .mk{background:#FF0000}
.bn{font-size:11.5px;color:var(--ink3);line-height:15px;font-weight:550}.bn a{color:var(--acc);font-weight:700;text-decoration:none}.red .bn a{color:#FF0000;text-decoration:underline}
.fl2{height:40px;border-radius:12px;background:rgba(8,16,26,.62);border:1px solid rgba(255,255,255,.11);display:flex;align-items:center;gap:8px;padding:0 12px;font-size:15px}
.red .fl2{background:#0A0000;border-color:#7A0000}
.fl2 .ph3{color:var(--ink3);font-weight:550}.fl2 .un{margin-left:auto;font-size:11.5px;color:var(--ink3);font-weight:600}
.fl2.filled{border:1.5px solid rgba(98,214,190,.5)}.red .fl2.filled{border-color:#FF0000}
.fl2 .fv2{font-weight:750;font-size:17px}.fl2 .der{display:flex;align-items:center;gap:5px;font-size:12px;font-weight:700;color:var(--ink2);margin-left:6px}
.fl2.filled .un{margin-left:2px}.fl2.filled .der{margin-left:auto}
.scale{padding:12px 14px 12px;border-radius:16px}
.scg{display:grid;grid-template-columns:repeat(9,1fr);gap:8px}
.sc{display:flex;flex-direction:column;gap:3px;align-items:flex-start;padding:7px 8px 7px;border-radius:12px;border:1px solid var(--line);background:rgba(255,255,255,.025)}
.sc .sq{font-size:11.5px;font-weight:750;margin-top:4px}.sc .sn{font-size:10.5px;color:var(--ink3);font-weight:600}.sc .sd{font-size:10.5px;color:var(--ink2);line-height:13px;margin-top:2px}
"""
def bortle_windows():
    nav=[('moon','Tonight',''),('cloud','Sky',''),('vote','Vote',''),('live','Live','bdg'),('array','Telescopes / Array',''),('quality','Quality','off'),('calib','Calibration',''),('masters','Masters',''),('archive','Archive','off'),('chat','Chat',''),('gallery','Gallery','off')]
    ni=''
    for i,l,st in nav:
        extra=''
        if st=='bdg': extra='<span class="bdg" style="background:var(--live);min-width:auto;height:18px;border-radius:5px;font-size:9.5px;letter-spacing:.06em;padding:0 5px">LIVE</span>'
        if st=='off': extra='<span class="soon">Soon</span>'
        ni+=f'<div class="ni {"off" if st=="off" else ""}">{ic(i)}<span>{l}</span>{extra}</div>'
    prof=f'''<div class="glass phc"><div class="av pic" style="width:56px;height:56px;--bgi:url(assets/av_justin_44.png);background-size:cover"><i class="hdot" style="width:14px;height:14px"></i></div>
<div class="pn"><div class="t1" style="font-size:18px;line-height:22px;display:flex;gap:8px;align-items:center">Justin<span class="hostt">HOST</span></div><div class="t3" style="font-size:12.5px">Member since Aug 2026 · 14 parties</div></div>
<div class="vd"></div><div class="pf"><div class="lbl" style="font-size:10.5px">Rig</div><div class="t1" style="font-size:13.5px;margin-top:3px">ASI2600MC · 600mm Newt</div><div class="t3" style="font-size:12px">Default rig picture</div></div>
<div class="vd"></div><div class="pf" style="flex:1.3"><div class="lbl" style="font-size:10.5px">Observing location</div><div class="t1" style="font-size:13.5px;margin-top:3px;display:flex;align-items:center;gap:6px"><span style="display:flex;width:15px;color:var(--ink3)">{ic("pin",2)}</span>Home · Central Maine</div><div class="t3" style="font-size:12px">44.91° N 69.63° W · <a style="color:var(--acc);font-weight:700">Change</a></div></div>
<div class="vd"></div><div class="pf bz"><div class="lbl" style="font-size:10.5px">Bortle</div><div style="display:flex;align-items:center;gap:8px;margin-top:3px">{bchip(EST,"md")}<span class="t3" style="font-size:12px">Estimated</span></div></div></div>'''
    cards=''.join(f'<div style="min-width:0">{bcard(s,c,False)}</div>' for s,c in [('est','State 1 · default'),('man','State 2 · override'),('sqm','State 3 · measured')])
    content=f'''<div class="phd"><div class="tt"><div class="h2">Profile</div><div class="sub">Your rig, location and sky darkness · shown to the party on your rig card</div></div><div class="acts"><div class="btn s" style="height:36px;font-size:13px">Cancel</div><div class="btn p" style="height:36px;font-size:13px">Save</div></div></div>
{prof}
<div class="row2"><div class="lbl">Sky darkness · three states of the same card</div><span class="t3" style="font-size:12px">Precedence: <b style="color:var(--ink)">SQM reading</b> › manual pick › location estimate</span></div>
<div class="bcols">{cards}</div>
{scale_strip()}'''
    css=open('src/phase1.css').read()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}{RCSS}{BCSS}{BORTLE_CSS}{BW_CSS}</style></head><body class="{CLS}">{SVGDEF}
<div class="win"><div class="bgimg" style="background-image:url(assets/bg_app_starfield@3x.jpg)"></div><div class="bgscrim"></div>
<div class="tbar"><span class="mk0">{ic("star",2)}</span>Star Party<span class="sp"></span><span class="dots"><i></i><i></i><i></i></span></div>
<div class="side"><div class="brand"><div class="bm">{ic("star",2)}</div><div><b>Star Party</b><span>Host app</span></div></div>
<div class="pty"><div class="th img" style="background-image:url(assets/m42.jpg);background-size:cover"></div><div><div class="a">Orion</div><div class="b">M42 · 8 online</div></div><span class="chev">{ic("chevd")}</span></div>
<div class="nav">{ni}</div>
<div class="sfoot"><div class="nv"><i></i>Night vision<span class="tg"></span></div><div class="me meon">{av(RIGS[0],30)}<div><div class="t">Justin</div><div class="s">Host · ASI2600MC</div></div></div></div></div>
<div class="main">{content}</div></div></body></html>'''
BW_CSS="""
.tbar .mk0{width:16px;height:16px;border-radius:5px;background:var(--pri-bg);color:var(--pri);display:grid;place-items:center}.tbar .mk0 svg{width:11px;height:11px}
.main{padding:14px 18px 14px;display:flex;flex-direction:column;gap:9px}
.phd{height:48px;align-items:center;flex:none}.h2{margin-top:0}
.phc{display:flex;align-items:center;gap:16px;padding:10px 16px;border-radius:16px;flex:none}
.phc .pn{min-width:190px}.vd{width:1px;align-self:stretch;background:var(--line)}.phc .pf{flex:1;min-width:0}.phc .bz{flex:none}
.row2{display:flex;align-items:baseline;justify-content:space-between;flex:none;margin-top:2px}
.bcols{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;flex:none}
.me.meon{border-radius:12px;border:1px solid var(--pri-line);background:var(--pri-bg)}
.bcard{height:auto}
.scale{flex:none}
"""
# ================= IPHONE =================
A_SB=open('sky.py').read().split("A_SB='")[1].split("'\nPH_CSS")[0]
def bortle_phone():
    cards=''.join(bcard(s,c) for s,c in [('est','State 1 · Estimated (default)'),('man','State 2 · Manual override'),('sqm','State 3 · SQM measured')])
    rows=''.join(f'<div class="srow2"><span style="width:44px;flex:none">{bchip(b,"md")}</span><div class="grow"><div class="t1" style="font-size:14px">{BNAME[b]}</div><div class="t3">SQM {("≥ 21.99" if b==1 else ("< 18.38" if b==9 else format(BSQM[b][0],".2f")+"–"+format(BSQM[b][1],".2f")))} · limiting mag {BNELM[b]}</div></div></div>' for b in range(1,10))
    body=f'''
<div class="tb"><div class="bk">{ic("back")}Settings</div><div class="tbr"><div class="ibtn">{ic("dots")}</div></div></div>
<div class="hd"><div class="kick">Your profile</div><div class="h1">Justin</div><div class="sub" style="font-size:14px;line-height:19px;margin-top:4px">Host · Member since Aug 2026</div></div>
<div class="body" style="margin-top:14px">
<div class="card" style="padding:14px 16px"><div class="row" style="gap:12px;align-items:center"><div class="av pic" style="width:52px;height:52px;--bgi:url(assets/av_justin_44.png);background-size:cover;position:relative"><i class="hdot" style="width:13px;height:13px"></i></div><div class="grow"><div class="t1" style="font-size:17px;display:flex;gap:7px;align-items:center">Justin<span class="hostt">HOST</span></div><div class="t3" style="font-size:12.5px;margin-top:2px">ASI2600MC · 600mm Newt</div></div><div style="text-align:right">{bchip(EST,"md")}<div class="t3" style="font-size:11px;margin-top:3px">Estimated</div></div></div>
<div class="row" style="margin-top:12px;padding-top:12px;border-top:1px solid var(--line);gap:10px"><span style="display:flex;width:18px;color:var(--ink3)">{ic("pin",2)}</span><div class="grow"><div class="t1" style="font-size:14px">Home · Central Maine</div><div class="t3">44.91° N 69.63° W</div></div><a style="color:var(--acc);font-weight:700;font-size:14px">Change</a></div></div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Sky darkness</div><span class="t3">SQM › manual › estimate</span></div>
<div style="display:flex;flex-direction:column;gap:14px;margin-top:8px">{cards}</div>
<div class="lbl" style="margin-top:20px">Bortle scale · darker sky first</div>
<div class="card" style="padding:4px 14px">{rows}</div>
<div class="t3" style="margin:12px 4px 0;line-height:16px">Light-pollution estimate: data source TBD. SQM ranges are approximate and map to the nearest Bortle class.</div>
<div style="height:120px"></div></div>
<div class="dock"><div class="row"><div class="btn s" style="flex:0 0 120px">Cancel</div><div class="btn p">Save</div></div></div><div class="hi"></div>'''
    css=open('src/v5_phone.css').read()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}{RCSS}{BCSS}{BORTLE_CSS}{BP_CSS}</style></head><body class="{CLS}">{SVGDEF}
<div class="ph"><div class="bgimg" style="background-image:url(assets/bg_app_starfield@3x.jpg);background-size:cover;background-repeat:repeat-y"></div><div class="bgscrim" style="background:linear-gradient(180deg,rgba(3,6,11,.30) 0%,rgba(3,6,11,.62) 12%,rgba(3,6,11,.84) 40%,rgba(3,6,11,.92) 100%)"></div>{A_SB}{body}</div></body></html>'''
BP_CSS="""
.red{--glass:#0A0000;--glass2:#140000;--hair:#4D0000;--hl:none}.red .card,.red .kvi,.red .seg,.red .glass{background:#0A0000!important;border-color:#4D0000!important;box-shadow:none!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important}.red .hostt{color:#FF0000!important;border-color:#7A0000!important}.red .hdot{background:#FF0000!important;border-color:#000!important}
.red .bgimg,.red .bgscrim{display:none}.red .ph{background:#000!important}.red .av{filter:url(#redify)}
html,body{height:auto!important;overflow:visible!important}
.ph{height:auto!important;min-height:844px;padding-bottom:0}.dock{position:absolute}.hi{position:absolute}
.hostt{display:inline-block;font-size:9px;font-weight:800;letter-spacing:.06em;color:var(--pri);border:1px solid rgba(242,166,94,.5);border-radius:4px;padding:0 4px;line-height:13px}
.bcard{padding:14px 14px 14px;height:auto}.bcap{font-size:11.5px}
.pk{height:40px}
.srow2{display:flex;align-items:center;gap:12px;padding:9px 0;border-top:1px solid var(--line)}.srow2:first-child{border-top:0}
"""
if __name__=='__main__':
    open(f'bortle_windows{SFX}.html','w').write(bortle_windows()); open(f'bortle_iphone{SFX}.html','w').write(bortle_phone()); print('built bortle',SFX)
