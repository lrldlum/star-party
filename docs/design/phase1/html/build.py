#!/usr/bin/env python3
"""Star Party Phase 1 live dashboard mockups (design only). Builds windows.html + iphone.html from one fictional data set."""
import html, json, sys
E=html.escape
# ---------------- data (fictional, consistent) ----------------
# per-rig segments: (filter, exposure_s, accepted, rejected)
RIGS=[
 dict(name='Justin',host=True, av='av_justin_32.png',status='imaging',  age=38,  tgt='M42',cur=('OSC',180),segs=[('OSC',180,64,3)],up=('synced',)),
 dict(name='Maya',  av='av_c_maya.png',  status='imaging',  age=71,  tgt='M42',cur=('OSC',120),segs=[('OSC',120,70,5)],up=('synced',)),
 dict(name='Sam',   av='av_c_nova.png',  status='uploading',age=212, tgt='M42',cur=('OIII',300),segs=[('OIII',300,18,1)],up=('uploading',81)),
 dict(name='Amy',   av='rig_amy_192.jpg',status='imaging',  age=95,  tgt='M42',cur=('Ha',300),segs=[('Ha',300,26,1)],up=('synced',)),
 dict(name='Dev',   av='rig_dev_192.jpg',status='imaging',  age=12,  tgt='M42',cur=('Ha',300),segs=[('Ha',300,22,2)],up=('rejected',)),
 dict(name='Eve',   av='rig_eve_192.jpg',status='uploading',age=340, tgt='M42',cur=('R',120),segs=[('L',120,36,2),('R',120,14,1)],up=('queued',9)),
 dict(name='Marco', av='rig_marco_192.jpg',status='imaging',age=51, tgt='M42',cur=('B',180),segs=[('L',180,30,2),('G',180,24,1),('B',180,22,1)],up=('synced',)),
 dict(name='Jenna', av='rig_jenna_192.jpg',status='idle',   age=840, tgt='M43',cur=('R',180),segs=[('R',180,28,2)],up=('synced',)),
 dict(name='Rowan', av='rig_rowan_192.jpg',status='offline',age=2580,tgt='M42',cur=('OSC',240),segs=[('OSC',240,24,4)],up=('synced',)),
 dict(name='Leo',   av='av_c_leo.png',   status='offline',age=4320,tgt='M42',cur=('Ha',300),segs=[('Ha',300,14,0)],up=('failed',)),
]
FILTERS=['L','R','G','B','Ha','OIII','OSC']
FCOL={'L':'--f-l','R':'--f-r','G':'--f-g','B':'--f-b','Ha':'--f-ha','OIII':'--f-oiii','OSC':'--f-osc'}
tot=dict(acc=0,rej=0,s=0.0); byf={f:dict(s=0.0,n=0) for f in FILTERS}
for r in RIGS:
    acc=sum(s[2] for s in r['segs']); rej=sum(s[3] for s in r['segs'])
    r['acc'],r['rej']=acc,rej; r['recv']=acc+rej; r['rate']=acc/(acc+rej)
    r['h_up']=sum((s[2]+s[3])*s[1] for s in r['segs'])/3600
    r['h_acc']=sum(s[2]*s[1] for s in r['segs'])/3600
    tot['acc']+=acc; tot['rej']+=rej; tot['s']+=sum(s[2]*s[1] for s in r['segs'])
    for f,e,a,_ in r['segs']: byf[f]['s']+=a*e; byf[f]['n']+=a
recv=tot['acc']+tot['rej']; rate=tot['acc']/recv
online=sum(1 for r in RIGS if r['status']!='offline')
cnt={k:sum(1 for r in RIGS if r['status']==k) for k in ['imaging','uploading','idle','offline']}
STORE=dict(used=363.8,free=148.2); STORE['cap']=STORE['used']+STORE['free']
PREVIEW_AGE=42; VER=42
def hm(h): 
    m=round(h*60); return f"{m//60}h {m%60:02d}m"
def hmin(s): m=round(s/60); return f"{m//60}:{m%60:02d}"
def ago(s):
    if s<60: return f"{s} s ago"
    if s<3600: return f"{s//60} min ago"
    return f"{s//3600} h {(s%3600)//60:02d} m ago"
if '--check' in sys.argv:
    print(json.dumps(dict(acc=tot['acc'],rej=tot['rej'],rate=round(rate,4),h=round(tot['s']/3600,2),online=online,cnt=cnt,byf={k:round(v['s']/3600,2) for k,v in byf.items()}),indent=1)); sys.exit()
# ---------------- icons ----------------
def ic(n,sw=1.75):
    P={
 'moon':'<path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/>',
 'vote':'<path d="M4 13l4 4 8-9"/><rect x="3" y="3" width="18" height="18" rx="4"/>',
 'live':'<circle cx="12" cy="12" r="2.2"/><path d="M7.8 7.8a6 6 0 000 8.4M16.2 7.8a6 6 0 010 8.4M5 5a10 10 0 000 14M19 5a10 10 0 010 14"/>',
 'array':'<rect x="3" y="3" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="2"/>',
 'quality':'<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>',
 'calib':'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
 'masters':'<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/>',
 'archive':'<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 002 2h10a2 2 0 002-2V9M10 13h4"/>',
 'chat':'<path d="M4 6.5A2.5 2.5 0 016.5 4h11A2.5 2.5 0 0120 6.5v8a2.5 2.5 0 01-2.5 2.5H10l-4.5 3.5V17A1.5 1.5 0 014 15.5z"/>',
 'gallery':'<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-8 8"/>',
 'back':'<path d="M15 5l-7 7 7 7"/>','chev':'<path d="M9 5l7 7-7 7"/>','chevd':'<path d="M5 9l7 7 7-7"/>',
 'dots':'<circle cx="5" cy="12" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="19" cy="12" r="1.3" fill="currentColor"/>',
 'check':'<path d="M5 12.5l4.5 4.5L19 7"/>','x':'<path d="M6 6l12 12M18 6L6 18"/>',
 'up':'<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3"/>',
 'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
 'refresh':'<path d="M20 11a8 8 0 00-14-4.5L4 9M4 4v5h5M4 13a8 8 0 0014 4.5L20 15M20 20v-5h-5"/>',
 'hdd':'<rect x="3" y="13" width="18" height="7" rx="2.5"/><path d="M5 13l2.5-8h9L19 13M7.5 16.5h.01M11 16.5h4"/>',
 'users':'<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0113 0M16 4.8a3.5 3.5 0 010 6.4M18 14.2a6.5 6.5 0 013.5 5.8"/>',
 'pause':'<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
 'plus':'<path d="M12 5v14M5 12h14"/>','sparkle':'<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>',
 'zoom':'<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
 'star':'<path d="M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.5 6.6 19.5l1.2-6L3.3 9.3l6.1-.7z"/>',
 'tele':'<path d="M4 10l13-6 2 4-13 6z"/><path d="M11 12l-3 9M11 12l4 9M8.5 13.5L11 12"/>',
 'lock':'<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
 'sig':'<path d="M5 19v-3M10 19v-7M15 19V9M20 19V5"/>',
    }[n]
    return f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{P}</svg>'
def dot(c): return f'<i style="width:7px;height:7px;border-radius:50%;background:{c};display:inline-block;flex:none"></i>'
STAT={'imaging':('Imaging','ok','var(--acc)'),'uploading':('Uploading','pri','var(--pri)'),'idle':('Idle','mut2','var(--ink3)'),'offline':('Offline','off','var(--ink3)')}
def status_chip(k,sm=True):
    lbl,cls,c=STAT[k]
    d={'imaging':f'<i class="pd"></i>','uploading':ic('up',2),'idle':dot('var(--ink3)'),'offline':'<i class="hole"></i>'}[k]
    return f'<span class="sch {cls}">{d}{lbl}</span>'
def upload_cell(u,wide=True):
    k=u[0]
    if k=='synced': return f'<span class="up ok">{ic("check",2.2)}Synced</span>'
    if k=='uploading': return f'<span class="up pr">{ic("up",2)}Uploading {u[1]}%</span>'
    if k=='queued': return f'<span class="up mu">{ic("clock",2)}Queued · {u[1]}</span>'
    if k=='rejected': return f'<span class="up er">{ic("x",2.2)}Last rejected</span>'
    return f'<span class="up er">{ic("x",2.2)}Failed</span>'
def av(r,s=32):
    h='<i class="hdot"></i>' if r.get('host') else ''
    ring='border:1px solid var(--hair)' if not r['av'].startswith('av_') else ''
    src=r['av']
    if s>=36 and src.startswith('av_'): src='av_justin_44.png' if 'justin' in src else src.replace('.png','_44.png')
    return f'<div class="av" style="width:{s}px;height:{s}px;background-image:url(assets/{src});background-size:cover;{ring}">{h}</div>'
def fdot(f): return f'<i class="fdot" style="background:var({FCOL[f]})"></i>'
SVGDEF='<svg width="0" height="0" style="position:absolute"><filter id="redify" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="0.40 0.75 0.25 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0"/></filter></svg>'
SHARED_CSS="""
:root{--f-osc:#F2A65E;--f-l:#DCE6F0;--f-r:#FF7A7A;--f-g:#7FD88F;--f-b:#7FA8FF;--f-ha:#E0566A;--f-oiii:#62D6BE}
.red{--f-osc:#FF0000;--f-l:#FF0000;--f-r:#D00000;--f-g:#A00000;--f-b:#780000;--f-ha:#E00000;--f-oiii:#B00000}
.av{position:relative}

.sch{display:inline-flex;align-items:center;gap:6px;height:24px;padding:0 10px 0 9px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap;border:1px solid transparent;letter-spacing:.005em}
.sch svg{width:13px;height:13px}
.sch.ok{color:var(--acc);background:var(--acc-bg);border-color:rgba(98,214,190,.28)}
.sch.pri{color:var(--pri);background:rgba(242,166,94,.13);border-color:rgba(242,166,94,.34)}
.sch.mut2{color:var(--ink2);background:rgba(163,180,197,.10);border-color:rgba(163,180,197,.22)}
.sch.off{color:var(--ink3);background:transparent;border:1px dashed var(--line2)}
.pd{width:7px;height:7px;border-radius:50%;background:var(--acc);box-shadow:0 0 0 3px rgba(98,214,190,.22);display:inline-block}
.hole{width:7px;height:7px;border-radius:50%;border:1.5px solid var(--ink3);display:inline-block}
.up{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:650;white-space:nowrap}
.up svg{width:13px;height:13px}
.up.ok{color:var(--acc)}.up.pr{color:var(--pri)}.up.mu{color:var(--ink2)}.up.er{color:var(--err)}
.fdot{width:9px;height:9px;border-radius:50%;display:inline-block;flex:none}
.hdot{position:absolute;right:-2px;bottom:-2px;width:11px;height:11px;border-radius:50%;background:var(--pri);border:2px solid #0B1520}
.mbar{height:4px;border-radius:2px;background:var(--track);overflow:hidden}.mbar i{display:block;height:100%;border-radius:2px;background:linear-gradient(90deg,var(--pri),var(--pri2))}
.hostt{display:inline-block;font-size:9px;font-weight:800;letter-spacing:.06em;color:var(--pri);border:1px solid rgba(242,166,94,.5);border-radius:4px;padding:0 4px;line-height:13px;vertical-align:1px}
.red .sch.ok,.red .sch.pri,.red .sch.mut2{background:#140000;border-color:#4D0000;color:#FF0000}.red .sch.off{color:#7A0000;border-color:#4D0000}
.red .pd{background:#FF0000;box-shadow:none}.red .hole{border-color:#7A0000}.red .up.ok,.red .up.pr,.red .up.mu,.red .up.er{color:#FF0000}
.red .mbar i{background:#FF0000}.red .hdot{background:#FF0000}
"""
def stack_tile_overlay():
    return ''
cls='red' if '--red' in sys.argv else ''
suffix='_red' if cls else ''
# ================= WINDOWS =================
def win():
    nav=[('moon','Tonight',''),('vote','Vote',''),('live','Live','on'),('array','Telescopes / Array',''),('quality','Quality','off'),('calib','Calibration',''),('masters','Masters',''),('archive','Archive','off'),('chat','Chat',''),('gallery','Gallery','off')]
    ni=''
    for i,l,st in nav:
        extra=''
        if st=='on': extra=f'<span class="bdg" style="background:var(--live);min-width:auto;height:18px;border-radius:5px;font-size:9.5px;letter-spacing:.06em;padding:0 5px">LIVE</span>'
        if st=='off': extra='<span class="soon">Soon</span>'
        ni+=f'<div class="ni {st}">{ic(i)}<span>{l}</span>{extra}</div>'
    kp=lambda k,v,s,extra='',ico='':f'<div class="kvi" style="flex:1"><div class="k">{ico}{k}</div><div class="v">{v}</div>{extra}<div class="s">{s}</div></div>'
    k1=kp('Array online',f'{online}<small>/ {len(RIGS)}</small>',f'<b class="ok">{cnt["imaging"]} imaging</b> · <b class="pr">{cnt["uploading"]} uploading</b> · {cnt["idle"]} idle',ico=ic('users'))
    k2=kp('Integration',hm(tot['s']/3600),f'accepted exposure · {tot["s"]/3600:.2f} h',ico=ic('clock'))
    k3=kp('Accept rate',f'{rate*100:.1f}<small>%</small>',f'<b class="ok">{tot["acc"]} accepted</b> · <b class="er">{tot["rej"]} rejected</b>',
          extra=f'',ico=ic('check'))
    pct=STORE['used']/STORE['cap']*100
    k4=kp('Host storage',f'{STORE["free"]:.1f}<small>GB free</small>',f'{STORE["used"]:.1f} of {STORE["cap"]:.0f} GB used · {pct:.0f}%',ico=ic('hdd'))
    # slim bars inside k3,k4
    def withbar(k,a,colA,colB=None,bgc='var(--track)'):
        b=f'<div class="bar" style="height:5px;margin-top:7px;background:{colB or bgc}"><i style="width:{a}%;background:{colA}"></i></div>'
        return k.replace('<div class="s">',b+'<div class="s" style="margin-top:6px">',1)
    k3=withbar(k3,rate*100,'var(--acc)','rgba(255,122,122,.55)')
    k4=withbar(k4,pct,'linear-gradient(90deg,var(--pri),var(--pri2))')
    k1=withbar(k1,0,'var(--acc)') .replace('<div class="bar" style="height:5px;margin-top:7px;background:var(--track)"><i style="width:0%;background:var(--acc)"></i></div>',
        '<div class="bar" style="height:5px;margin-top:7px;gap:2px;background:transparent">'+''.join(f'<i style="flex:1;border-radius:3px;background:{c}"></i>' for r in RIGS for c in [{'imaging':'var(--acc)','uploading':'var(--pri)','idle':'var(--ink3)','offline':'var(--line2)'}[r['status']]])+'</div>')
    k2=withbar(k2,0,'var(--pri)').replace('<div class="bar" style="height:5px;margin-top:7px;background:var(--track)"><i style="width:0%;background:var(--pri)"></i></div>',
        '<div class="bar" style="height:5px;margin-top:7px;gap:2px;background:transparent">'+''.join(f'<i style="width:{byf[f]["s"]/tot["s"]*100:.2f}%;border-radius:2px;background:var({FCOL[f]})"></i>' for f in FILTERS if byf[f]['s'])+'</div>')
    # array rows
    rows=''
    for r in RIGS:
        f,e=r['cur']; off=' style="opacity:.55"' if r['status']=='offline' else (' style="opacity:.82"' if r['status']=='idle' else '')
        host='<span class="hostt">HOST</span>' if r.get('host') else ''
        rows+=f'''<div class="ar"{off}><div class="c1">{av(r,32)}<div style="min-width:0"><div class="t1 ell" style="font-size:13.5px;display:flex;gap:6px;align-items:center">{r["name"]}{host}</div><div class="t3">{ago(r["age"])}</div></div></div>
<div class="c2">{status_chip(r["status"])}</div>
<div class="c3"><div style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:700">{fdot(f)}{f}<span class="mu" style="font-weight:600">{e} s</span></div><div class="t3">{r["tgt"]}</div></div>
<div class="c4">{upload_cell(r["up"])}{'<div class="mbar" style="margin-top:6px;width:96px"><i style="width:%d%%"></i></div>'%r["up"][1] if r["up"][0]=="uploading" else ''}</div>
<div class="c5"><div style="font-size:13px;font-weight:700"><span class="ok">{r["acc"]}</span> <span class="mu" style="font-weight:500">/</span> <span class="er">{r["rej"]}</span></div><div class="t3">{r["rate"]*100:.0f}% acc.</div></div>
<div class="c6"><div class="hh mu">{ic("up",2.2)}{r["h_up"]:.2f} h</div><div class="hh ok">{ic("check",2.4)}{r["h_acc"]:.2f} h</div></div></div>'''
    legend=f'<span class="legend">{status_chip("imaging")}<span>&lt; 2 min</span>{status_chip("uploading")}<span>&lt; 10 min</span>{status_chip("idle")}<span>&lt; 30 min</span>{status_chip("offline")}<span>older</span></span>'
    # filters card
    mx=max(v['s'] for v in byf.values())
    frows=''
    for f in FILTERS:
        v=byf[f]
        frows+=f'<div class="fr"><div class="fl">{fdot(f)}<b>{f}</b></div><div class="bar" style="height:8px;flex:1"><i style="width:{v["s"]/mx*100:.1f}%;background:var({FCOL[f]});border-radius:4px"></i></div><div class="fv">{hm(v["s"]/3600)}</div><div class="fn mu">{v["n"]} fr</div></div>'
    content=f'''
<div class="phd"><div class="tt"><div class="h2">Orion<span class="livechip"><i style="width:7px;height:7px;border-radius:50%;background:#fff"></i>LIVE</span></div><div class="sub">M42 · Orion Nebula · host dashboard · {len(RIGS)} rigs</div></div>
<div class="acts"><span class="chip ok" style="height:32px;padding:0 12px">{ic("users")}{online}/{len(RIGS)} online</span><div class="btn s" style="height:36px;font-size:13.5px">{ic("pause")}Pause preview</div><div class="btn p" style="height:36px;font-size:13.5px">{ic("plus")}Invite</div></div></div>
<div class="kprow">{k1}{k2}{k3}{k4}</div>
<div class="cols">
 <div class="lcol">
  <div class="stage" style="height:226px"><div class="img" style="background-image:url(assets/m42.jpg);background-position:42% 50%;background-size:cover"></div><div class="dim" style="background:rgba(3,6,11,.18)"></div>
   <div class="ov" style="left:12px;top:12px;display:flex;gap:6px"><span class="livechip"><i style="width:7px;height:7px;border-radius:50%;background:#fff"></i>LIVE · v{VER}</span></div>
   <div class="ov" style="right:12px;top:12px"><span class="gchip">Combined</span></div>
   <div class="ov" style="left:12px;bottom:12px;display:flex;gap:6px"><span class="gchip" style="height:28px">{ic("refresh",2)}Preview · updated {PREVIEW_AGE} s ago</span></div>
   <div class="ov" style="right:12px;bottom:12px"><span class="gchip">Asinh · auto</span></div></div>
  <div class="glass fcard"><div class="ch" style="padding-bottom:6px"><div class="lbl">Integration by filter</div><div class="r"><b style="font-size:15px;color:var(--ink)">{hm(tot["s"]/3600)}</b>total</div></div>{frows}<div class="t3" style="padding:6px 14px 0">Accepted frames only · rejected frames excluded</div></div>
 </div>
 <div class="glass acard"><div class="ch" style="padding-bottom:8px"><div><div class="lbl">Live array</div><div class="t3" style="margin-top:2px">Current exposure and upload state</div></div></div>
  <div class="ah"><div class="c1">Rig</div><div class="c2">Status</div><div class="c3">Filter · exp</div><div class="c4">Upload</div><div class="c5">Frames</div><div class="c6" style="white-space:nowrap;display:flex;justify-content:flex-end;align-items:center;gap:3px">Hours <span style="width:11px;display:flex">{ic("up",2.4)}</span>/<span style="width:11px;display:flex">{ic("check",2.6)}</span></div></div>
  {rows}<div class="afoot">{legend}</div></div>
</div>'''
    css=open('src/phase1.css').read()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}
.win{{background:#03060B}}
.main{{padding:14px 18px 16px;display:flex;flex-direction:column;gap:12px}}
.phd{{height:48px;align-items:center;flex:none}}
.h2{{margin-top:0}}
.kprow{{display:flex;gap:12px;flex:none}}
.kprow .kvi{{padding:10px 14px 11px}}
.cols{{display:flex;gap:14px;flex:1;min-height:0}}
.lcol{{width:342px;display:flex;flex-direction:column;gap:12px;flex:none}}
.fcard{{flex:1;display:flex;flex-direction:column}}
.fr{{display:flex;align-items:center;gap:10px;padding:0 14px;height:34px}}
.fl{{width:52px;display:flex;align-items:center;gap:7px;font-size:13px}}
.fv{{width:62px;text-align:right;font-size:13px;font-weight:700}}.fn{{width:38px;text-align:right;font-size:11.5px}}
.acard{{flex:1;min-width:0;display:flex;flex-direction:column}}
.ah,.ar{{display:flex;align-items:center;gap:8px;padding:0 14px}}
.ah{{height:26px;border-top:1px solid var(--line);font-size:10.5px;font-weight:750;letter-spacing:.07em;text-transform:uppercase;color:var(--ink3)}}
.ar{{height:44px;border-top:1px solid var(--line)}}
.ar:hover{{background:rgba(255,255,255,.02)}}
.c1{{width:136px;display:flex;align-items:center;gap:9px;flex:none;min-width:0}}
.c2{{width:96px;flex:none}}.c3{{width:88px;flex:none}}.c4{{width:108px;flex:none}}.c5{{width:86px;flex:none}}.c6{{flex:1;text-align:right;min-width:0}}
.ah .c6{{text-align:right}}
.afoot{{margin-top:auto;border-top:1px solid var(--line);height:34px;display:flex;align-items:center;padding:0 14px}}
.hh{{display:flex;align-items:center;justify-content:flex-end;gap:4px;font-size:12.5px;font-weight:700;line-height:17px}}.hh svg{{width:11px;height:11px}}
.legend{{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--ink3);font-weight:600}}.legend .sch{{height:20px;font-size:11px;padding:0 8px 0 7px}}.legend .sch svg{{width:11px;height:11px}}
.stage .ov{{position:absolute}}
.gchip{{display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 10px;border-radius:13px;font-size:12px;font-weight:700;color:#EEF3F8;background:rgba(3,6,11,.62);border:1px solid rgba(255,255,255,.14);backdrop-filter:blur(10px);white-space:nowrap}}.gchip svg{{width:13px;height:13px}}
</style></head><body class="{cls}">{SVGDEF}
<div class="win"><div class="bgimg" style="background-image:url(assets/bg_app_starfield@3x.jpg)"></div><div class="bgscrim"></div>
<div class="tbar"><span class="mk">{ic("star",2)}</span>Star Party<span class="sp"></span><span class="dots"><i></i><i></i><i></i></span></div>
<div class="side"><div class="brand"><div class="bm">{ic("star",2)}</div><div><b>Star Party</b><span>Host app</span></div></div>
<div class="pty"><div class="th img" style="background-image:url(assets/m42.jpg);background-size:cover"></div><div><div class="a">Orion</div><div class="b">M42 · {online} online</div></div><span class="chev">{ic("chevd")}</span></div>
<div class="nav">{ni}</div>
<div class="sfoot"><div class="nv"><i></i>Night vision<span class="tg"></span></div><div class="me">{av(RIGS[0],30)}<div><div class="t">Justin</div><div class="s">Host · ASI2600MC</div></div></div></div></div>
<div class="main">{content}</div></div></body></html>'''
# ================= IPHONE =================
def phone():
    sb='<div class="sb"><span>9:41</span><span class="ic"><svg width="18" height="12" viewBox="0 0 18 12"><rect x="0" y="8" width="3" height="4" rx="1" fill="currentColor"/><rect x="5" y="5.5" width="3" height="6.5" rx="1" fill="currentColor"/><rect x="10" y="3" width="3" height="9" rx="1" fill="currentColor"/><rect x="15" y="0" width="3" height="12" rx="1" fill="currentColor"/></svg><svg width="27" height="13" viewBox="0 0 27 13"><rect x=".5" y=".5" width="23" height="12" rx="3.5" stroke="currentColor" opacity=".4" fill="none"/><rect x="2.5" y="2.5" width="17" height="8" rx="2" fill="currentColor"/></svg></span></div>'
    pct=STORE['used']/STORE['cap']*100
    seg='<div style="display:flex;gap:2px;margin-top:8px">'+''.join(f'<i style="flex:1;height:5px;border-radius:3px;background:{ {"imaging":"var(--acc)","uploading":"var(--pri)","idle":"var(--ink3)","offline":"var(--line2)"}[r["status"]] }"></i>' for r in RIGS)+'</div>'
    fseg='<div style="display:flex;gap:2px;margin-top:8px">'+''.join(f'<i style="width:{byf[f]["s"]/tot["s"]*100:.2f}%;height:5px;border-radius:3px;background:var({FCOL[f]})"></i>' for f in FILTERS)+'</div>'
    rseg=f'<div class="bar" style="height:5px;margin-top:8px;background:rgba(255,122,122,.55)"><i style="width:{rate*100:.1f}%;background:var(--acc)"></i></div>'
    kv=f'''<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
<div class="kvi"><div class="k">Array online</div><div class="v">{online}<small>/ {len(RIGS)}</small></div>{seg}<div class="t3" style="margin-top:6px;font-size:11.5px">{cnt["imaging"]} imaging · {cnt["uploading"]} uploading<br>{cnt["idle"]} idle · {cnt["offline"]} offline</div></div>
<div class="kvi"><div class="k">Integration</div><div class="v">{hm(tot["s"]/3600)}</div>{fseg}<div class="t3" style="margin-top:6px;font-size:11.5px">accepted · {tot["s"]/3600:.2f} h total</div></div>
<div class="kvi"><div class="k">Accept rate</div><div class="v">{rate*100:.1f}<small>%</small></div>{rseg}<div class="t3" style="margin-top:6px;font-size:11.5px"><b style="color:var(--acc)">{tot["acc"]} in</b> · <b style="color:var(--err)">{tot["rej"]} rejected</b></div></div>
<div class="kvi"><div class="k">My hours</div><div class="v">{RIGS[1]["h_acc"]:.2f}<small>h accepted</small></div><div class="t3" style="margin-top:8px;font-size:11.5px">{RIGS[1]["acc"]} in · {RIGS[1]["rej"]} rejected · {RIGS[1]["rate"]*100:.0f}%</div><div class="t3" style="font-size:11.5px">of {RIGS[1]["h_up"]:.2f} h uploaded</div></div></div>'''
    # filter bars
    mx=max(v['s'] for v in byf.values())
    fr=''.join(f'<div class="row" style="gap:10px;height:30px"><div style="width:50px;display:flex;align-items:center;gap:7px;font-size:13.5px;font-weight:700">{fdot(f)}{f}</div><div class="bar" style="flex:1;height:8px"><i style="width:{byf[f]["s"]/mx*100:.1f}%;background:var({FCOL[f]})"></i></div><div style="width:58px;text-align:right;font-size:13.5px;font-weight:700">{hm(byf[f]["s"]/3600)}</div></div>' for f in FILTERS)
    # array rows
    ar=''
    for r in RIGS:
        f,e=r['cur']; dim=' style="opacity:.55"' if r['status']=='offline' else (' style="opacity:.85"' if r['status']=='idle' else '')
        host=' <span class="hostt">HOST</span>' if r.get('host') else ''
        prog=f'<div class="mbar" style="margin-top:7px"><i style="width:{r["up"][1]}%"></i></div>' if r['up'][0]=='uploading' else ''
        ar+=f'''<div class="row" style="padding:10px 0;border-top:1px solid var(--line);align-items:flex-start;gap:11px"{dim}>{av(r,36)}<div class="grow"><div class="row" style="gap:6px"><span class="t1 ell" style="font-size:15px">{r["name"]}{host}</span><span class="grow"></span>{status_chip(r["status"])}</div>
<div class="row" style="gap:8px;margin-top:5px"><span class="t3" style="display:flex;align-items:center;gap:6px;font-weight:600">{fdot(f)}<b style="color:var(--ink);font-weight:700">{f}</b> · {e} s · {r["tgt"]}</span><span class="grow"></span>{upload_cell(r["up"])}</div>{prog}
<div class="t3" style="margin-top:4px;font-size:11.5px">{r["acc"]} in · {r["rej"]} rejected · last frame {ago(r["age"])}</div></div></div>'''
    # hours rows
    hmax=max(r['h_up'] for r in RIGS)
    hr=''
    for r in RIGS:
        hr+=f'''<div style="padding:9px 0;border-top:1px solid var(--line)"><div class="row" style="gap:10px">{av(r,26)}<span class="t1 grow ell" style="font-size:14.5px">{r["name"]}</span><span style="font-size:13px;font-weight:700"><span style="color:var(--acc)">{r["h_acc"]:.2f}</span> <span class="mu" style="font-weight:500">/</span> {r["h_up"]:.2f} h</span></div>
<div style="position:relative;height:6px;border-radius:3px;background:var(--track);margin-top:8px;margin-left:36px"><i style="position:absolute;left:0;top:0;height:6px;border-radius:3px;width:{r["h_up"]/hmax*100:.1f}%;background:rgba(163,180,197,.38)"></i><i style="position:absolute;left:0;top:0;height:6px;border-radius:3px;width:{r["h_acc"]/hmax*100:.1f}%;background:var(--acc)"></i></div></div>'''
    body=f'''
<div class="tb"><div class="bk">{ic("back")}Parties</div><div class="tbr"><div class="ibtn">{ic("dots")}</div></div></div>
<div class="hd"><div class="kick">Orion · Live party</div><div class="h1">M42 · Orion Nebula</div><div class="sub" style="font-size:14px;line-height:19px;margin-top:4px">Hosted by Justin · {len(RIGS)} rigs · {online} online</div></div>
<div class="body" style="margin-top:14px">
<div class="tabs5"><div class="on">{ic("array")}Dashboard</div><div>{ic("masters")}Frames</div><div>{ic("clock")}Timeline</div></div>
<div class="stage" style="height:224px;margin-top:12px;border-radius:22px"><div class="img" style="background-image:url(assets/m42.jpg);background-position:42% 50%;position:absolute;inset:0"></div>
 <div class="ov" style="left:12px;top:12px"><span class="chip live" style="height:28px;font-weight:800"><i style="width:7px;height:7px;border-radius:50%;background:#fff"></i>LIVE · v{VER}</span></div>
 <div class="ov" style="right:12px;top:12px"><span class="gchip">{ic("zoom")}Tap to zoom</span></div>
 <div class="ov" style="left:12px;bottom:12px"><span class="gchip" style="height:28px">{ic("refresh",2)}Preview · updated {PREVIEW_AGE} s ago</span></div>
 <div class="ov" style="right:12px;bottom:12px"><span class="gchip">Asinh · auto</span></div></div>
<div style="margin-top:12px">{kv}</div>
<div class="row" style="margin-top:10px;gap:8px;padding:0 4px;color:var(--ink3)"><span style="display:flex;width:16px">{ic("hdd")}</span><span class="t3">Host PC · <b style="color:var(--ink2)">{STORE["free"]:.0f} GB free</b> of {STORE["cap"]:.0f} GB</span><span class="grow"></span><div class="bar" style="width:70px;height:4px"><i style="width:{pct:.0f}%;background:linear-gradient(90deg,var(--pri),var(--pri2))"></i></div></div>
<div class="lbl" style="margin-top:18px">Integration by filter</div>
<div class="card" style="padding:8px 16px 12px"><div class="row" style="padding:4px 0 6px"><span class="t2 grow">Accepted frames only</span><b style="font-size:17px">{hm(tot["s"]/3600)}</b></div>{fr}</div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Live array</div><span class="t3">{online}/{len(RIGS)} online</span></div>
<div class="card" style="margin-top:8px;padding:2px 16px 4px">{ar}</div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Hours by member</div><span class="t3"><b style="color:var(--acc)">accepted</b> / uploaded</span></div>
<div class="card" style="margin-top:8px;padding:2px 16px 6px">{hr}</div>
<div style="height:110px"></div></div>
<div class="dock"><div class="row"><div class="bb56">{ic("back")}<span>Back</span></div><div class="btn s" style="position:relative">{ic("chat")}Chat<span style="position:absolute;top:-6px;right:-2px;min-width:22px;height:22px;border-radius:11px;background:var(--live);color:#fff;font-size:12px;font-weight:800;display:grid;place-items:center">3</span></div><div class="btn p">{ic("up")}Add subs</div></div></div><div class="hi"></div>'''
    css=open('src/v5_phone.css').read()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}
html,body{{height:auto!important;overflow:visible!important}}
.ph{{height:auto!important;min-height:844px;padding-bottom:0}}
.dock{{position:absolute}}.hi{{position:absolute}}
.stage{{position:relative;overflow:hidden;border:1px solid var(--hair);box-shadow:var(--shadow);background:#02050A}}
.stage .ov{{position:absolute;z-index:3}}
.gchip{{display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 10px;border-radius:13px;font-size:12px;font-weight:700;color:#EEF3F8;background:rgba(3,6,11,.62);border:1px solid rgba(255,255,255,.14);backdrop-filter:blur(10px);white-space:nowrap}}.gchip svg{{width:14px;height:14px}}
.tabs5 div{{height:40px;font-size:14px}}
.hd .sub{{margin-top:4px}}
</style></head><body class="{cls}">{SVGDEF}
<div class="ph"><div class="bgimg" style="background-image:url(assets/bg_app_starfield@3x.jpg);background-size:cover;background-repeat:repeat-y"></div><div class="bgscrim" style="background:linear-gradient(180deg,rgba(3,6,11,.30) 0%,rgba(3,6,11,.62) 12%,rgba(3,6,11,.84) 40%,rgba(3,6,11,.92) 100%)"></div>{sb}{body}</div></body></html>'''
open(f'windows{suffix}.html','w').write(win()); open(f'iphone{suffix}.html','w').write(phone())
print('built',suffix)
