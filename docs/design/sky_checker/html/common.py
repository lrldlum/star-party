"""Shared bits for the Sky Checker + Bortle mockups (design only). Reuses the phase1 shell/data/icons via phase1_build_ref.py."""
import sys, os, json, math, html
HERE=os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
_src=open('phase1_build_ref.py').read().split('def stack_tile_overlay')[0]
exec(_src, globals())          # RIGS, ic, SHARED_CSS, av, SVGDEF, status_chip ...
RED='--red' in sys.argv; CLS='red' if RED else ''; SFX='_red' if RED else ''
_ic0=ic
XI={
 'cloud':'<path d="M7 18a4.5 4.5 0 01-.6-8.96A6 6 0 0118 10.5a3.75 3.75 0 01-.5 7.5z"/>',
 'drop':'<path d="M12 3.5s6 6.2 6 10.5a6 6 0 01-12 0C6 9.7 12 3.5 12 3.5z"/>',
 'wind':'<path d="M3 9h10a3 3 0 10-3-3M3 14h14a3 3 0 11-3 3M3 19h6"/>',
 'thermo':'<path d="M10 14.5V5a2 2 0 014 0v9.5a4 4 0 11-4 0z"/>',
 'eye':'<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
 'warnc':'<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5h.01"/>',
 'dash':'<path d="M6 12h12"/>',
 'pin':'<path d="M12 21s7-5.8 7-11a7 7 0 10-14 0c0 5.2 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>',
 'edit':'<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
 'gauge':'<path d="M3.5 17a9 9 0 1117 0"/><path d="M12 17l4.5-5"/>',
 'target':'<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2.5"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
 'info':'<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
 'sun':'<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4"/>',
 'user':'<circle cx="12" cy="8" r="4"/><path d="M4 20a8 8 0 0116 0"/>',
 'rig':'<path d="M4 10l13-6 2 4-13 6z"/><path d="M11 12l-3 9M11 12l4 9"/>',
}
def ic(n,sw=1.75):
    if n in XI: return f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{XI[n]}</svg>'
    return _ic0(n,sw)
_av0=av
def av(r,s=32):
    return _av0(r,s).replace('class="av"','class="av pic"').replace('background-image:url(','--bgi:url(')
# ---------- Bortle scale (dark -> bright sky) ----------
BNAME={1:'Excellent dark site',2:'Typical dark site',3:'Rural sky',4:'Rural / suburban transition',5:'Suburban sky',6:'Bright suburban sky',7:'Suburban / urban transition',8:'City sky',9:'Inner-city sky'}
BSQM={1:(21.99,22.0),2:(21.89,21.99),3:(21.69,21.89),4:(21.25,21.69),5:(20.49,21.25),6:(19.50,20.49),7:(18.94,19.50),8:(18.38,18.94),9:(0,18.38)}
BNELM={1:'7.6–8.0',2:'7.1–7.5',3:'6.6–7.0',4:'6.1–6.5',5:'5.6–6.0',6:'5.1–5.5',7:'4.6–5.0',8:'4.1–4.5',9:'≤ 4.0'}
BTYP={1:21.99,2:21.94,3:21.79,4:21.47,5:20.87,6:19.95,7:19.22,8:18.66,9:17.9}
def sqm_to_bortle(s):
    for b in range(1,10):
        lo,hi=BSQM[b]
        if s>=lo: return b
    return 9
def bchip(n,sz=''): return f'<span class="bch b{n} {sz}">B{n}</span>'
BCOL={1:'124,140,255',2:'91,164,255',3:'69,196,234',4:'98,214,190',5:'166,222,107',6:'246,203,98',7:'242,166,94',8:'255,122,122',9:'242,245,249'}
def _bcss():
    s='.bch{display:inline-flex;align-items:center;justify-content:center;min-width:28px;height:20px;padding:0 6px;border-radius:7px;font-weight:800;font-size:11.5px;letter-spacing:.02em;line-height:1;color:var(--bc);background:var(--bb);border:1px solid var(--bd);flex:none}\n'
    s+='.bch.sm{min-width:24px;height:17px;font-size:10.5px;padding:0 5px;border-radius:6px}.bch.lg{min-width:58px;height:58px;border-radius:17px;font-size:25px;border-width:1.5px}.bch.md{min-width:36px;height:26px;font-size:13.5px;border-radius:9px}\n'
    for b,c in BCOL.items():
        s+=f'.b{b}{{--bc:rgb({c});--bb:rgba({c},.16);--bd:rgba({c},.5)}}\n'
    # red night: brightness ramp only (text always red; fill + border get brighter with sky brightness; B8/B9 solid)
    fills=['#000','#080000','#100000','#1A0000','#240000','#300000','#3E0000','#FF0000','#FF0000']
    bords=['#4D0000','#5E0000','#700000','#880000','#A00000','#C00000','#E00000','#FF0000','#FF0000']
    for b in range(1,10):
        txt='#000' if b>=8 else '#FF0000'
        s+=f'.red .b{b}{{--bc:{txt};--bb:{fills[b-1]};--bd:{bords[b-1]}}}\n'
    s+='.red .b9{box-shadow:0 0 0 2px #000,0 0 0 3.5px #FF0000}\n'
    return s
BCSS=_bcss()
# ---------- go / fair / no-go ----------
RCSS="""
:root{--go:#6EDC93;--go-t:#8FE7AE;--go-bg:rgba(110,220,147,.15);--go-bd:rgba(110,220,147,.45);--fa:#F6CB62;--fa-bg:rgba(246,203,98,.17);--fa-bd:rgba(246,203,98,.5);--no:#FF7A7A;--no-t:#FF9A9A;--no-bg:rgba(255,92,92,.18);--no-bd:rgba(255,122,122,.5)}
.red{--go:#FF0000;--go-t:#FF0000;--go-bg:#FF0000;--go-bd:#FF0000;--fa:#FF0000;--fa-bg:#5A0000;--fa-bd:#C00000;--no:#B00000;--no-t:#B00000;--no-bg:#000;--no-bd:#7A0000}
.rt{--rc:var(--go);--rbg:var(--go-bg);--rbd:var(--go-bd)}
.rt.m{--rc:var(--fa);--rbg:var(--fa-bg);--rbd:var(--fa-bd)}
.rt.n{--rc:var(--no);--rbg:var(--no-bg);--rbd:var(--no-bd)}
.red .rt{--rc:#000}.red .rt.m{--rc:#FF0000}.red .rt.n{--rc:#C00000}
.rt.t{--rc:var(--ink3);--rbg:transparent;--rbd:var(--line2)}
.rdot{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;color:var(--rc);background:var(--rbg);border:1.5px solid var(--rbd);flex:none}
.rdot svg{width:13px;height:13px;stroke-width:2.6}
.rt.n .rdot{border-style:dashed}.red .rt.n .rdot{border-style:dashed}
.red .rt.g .rdot{box-shadow:0 0 0 1px #000 inset}
/* data cell tints: g / m / n (red night: brightness = quality) */
.tg{background:rgba(110,220,147,.15);color:var(--go-t)}.tm{background:rgba(246,203,98,.17);color:var(--fa)}.tn{background:rgba(255,92,92,.18);color:var(--no-t)}
.red .tg{background:#3E0000;color:#FF0000}.red .tm{background:#1C0000;color:#FF0000}.red .tn{background:transparent;color:#B00000;box-shadow:inset 0 0 0 1px #4D0000}
.red .av{filter:url(#redify)}
.av.pic{background-image:var(--bgi)!important;background-size:cover!important;background-position:center!important}
.red .hostt{color:#FF0000;border-color:#7A0000}
"""
def rate_cls(r): return {'g':'','m':' m','n':' n','t':' t'}[r]
RICON={'g':'check','m':'warnc','n':'x','t':'dash'}
def rdot(r): return f'<span class="rt{rate_cls(r)} g_{r}"><span class="rdot">{ic(RICON[r])}</span></span>'
# ---------- weather model (fictional, internally consistent) ----------
HOURS=[18,19,20,21,22,23,0,1,2,3,4,5]
def hlabel(h): return f"{h%12 or 12} {'AM' if h%24<12 else 'PM'}"
def dewpoint_f(tf,rh):
    t=(tf-32)/1.8; a,b=17.62,243.12; g=math.log(rh/100)+a*t/(b+t); td=b*g/(a-g); return td*1.8+32
ASTRO=json.load(open('astro.json'))
NIGHTS={
 '12-6':dict(dow='Sun',dn=6,tag='Tonight',
   low=[40,25,12,5,2,0,0,0,2,5,12,24],mid=[35,20,10,4,1,0,0,2,3,6,10,18],high=[20,15,12,10,8,6,4,5,6,9,14,20],
   see=[2,2,3,3,4,4,4,4,3,3,2,2],tr=[1,2,3,3,4,4,4,4,3,3,2,2],rh=[88,82,76,70,66,63,62,64,68,74,80,86],t=[24,22,21,19,18,17,16,16,15,15,15,16],
   w=[12,10,8,6,4,3,3,4,5,7,9,12],g=[22,18,14,11,8,6,6,7,9,13,16,21]),
 '12-7':dict(dow='Mon',dn=7,tag='',
   low=[6,4,3,3,3,2,2,3,4,5,6,8],mid=[4,4,6,8,10,10,12,10,8,6,6,8],high=[22,28,32,34,36,30,26,22,16,8,8,12],
   see=[3,3,3,2,2,3,3,3,3,4,4,3],tr=[3,3,3,2,2,3,3,3,3,4,4,3],rh=[66,68,70,72,74,72,70,68,66,64,64,66],t=[26,25,24,24,23,22,21,21,20,20,20,21],
   w=[14,15,16,14,12,10,9,8,8,8,9,10],g=[24,26,28,24,20,16,15,14,14,13,14,16]),
 '12-8':dict(dow='Tue',dn=8,tag='',
   low=[90,95,95,92,90,88,85,70,50,30,20,15],mid=[60,70,80,80,70,60,50,40,30,20,15,10],high=[50,60,70,60,55,50,40,30,20,15,10,10],
   see=[1,1,1,2,2,2,2,2,3,3,3,3],tr=[1,1,1,1,1,1,2,2,2,3,3,3],rh=[97,98,98,98,97,96,95,92,88,82,78,76],t=[29,29,30,30,30,29,28,26,24,22,20,19],
   w=[16,18,20,22,19,16,14,12,10,9,8,8],g=[26,30,34,36,32,28,24,20,17,15,14,14]),
 '12-9':dict(dow='Wed',dn=9,tag='',
   low=[0,0,0,0,0,0,0,0,0,0,0,2],mid=[0,0,0,0,0,0,0,0,0,0,2,3],high=[8,6,4,3,2,2,2,3,4,5,6,6],
   see=[4,4,4,5,5,5,5,4,4,4,3,3],tr=[4,4,5,5,5,5,5,5,4,4,4,3],rh=[58,60,62,64,66,70,74,78,82,86,90,92],t=[14,12,11,9,8,7,6,5,4,3,2,2],
   w=[5,4,3,3,2,2,2,3,3,3,4,5],g=[9,8,6,5,4,4,4,5,5,6,7,8]),
 '12-16':dict(dow='Wed',dn=16,tag='',   # illustrative moon-up night (not shown in the main screens)
   low=[0,0,0,0,0,0,0,0,0,0,2,4],mid=[0,0,0,0,0,0,0,0,0,0,0,0],high=[4,3,3,2,2,3,3,4,4,5,5,6],
   see=[4,4,4,4,4,4,4,4,4,3,3,3],tr=[4,4,4,4,4,4,4,4,4,4,3,3],rh=[60,62,64,64,66,66,68,70,72,74,76,78],t=[22,21,19,18,17,16,15,14,14,13,13,12],
   w=[4,4,3,3,3,3,4,4,5,5,6,6],g=[7,7,6,6,6,6,7,8,9,9,10,10]),
}
DELTA='+0'
def _tot(l,m,h): return round(100*(1-(1-l/100)*(1-m/100)*(1-h/100)))
def cloud_cls(v): return 'g' if v<=20 else ('m' if v<=50 else 'n')
def tr_cls(v): return 'g' if v>=3 else ('m' if v==2 else 'n')
def see_cls(v): return 'g' if v>=3 else 'm'
def rh_cls(v): return 'g' if v<85 else ('m' if v<95 else 'n')
def wind_cls(w,g): return 'g' if (w<=10 and g<=15) else ('m' if (w<=20 and g<=30) else 'n')
def dew_cls(sp): return 'n' if sp<=3 else ('m' if sp<=7 else 'g')     # n = High risk, m = Watch
def prep(key):
    N=dict(NIGHTS[key]); A=ASTRO[key]; N['A']=A; N['key']=key
    N['hrs']=[]
    for i,h in enumerate(HOURS):
        tot=_tot(N['low'][i],N['mid'][i],N['high'][i]); td=dewpoint_f(N['t'][i],N['rh'][i]); sp=N['t'][i]-td
        mal=A['moon_alt'][i]; sal=A['m42_alt'][i]
        twl = (h==5)       # 5 AM cell is partly astro twilight (dawn ~5:16)
        reasons=[]; r='g'
        def worst(a,b): return b if 'gmn'.index(b)>'gmn'.index(a) else a
        c=cloud_cls(tot); r=worst(r,c)
        r=worst(r,tr_cls(N['tr'][i])); 
        if see_cls(N['see'][i])=='m': r=worst(r,'m')
        r=worst(r,wind_cls(N['w'][i],N['g'][i]))
        dc=dew_cls(sp)
        if dc=='n': r=worst(r,'m')
        if round(mal)>=10 and A['illum']>=25: r=worst(r,'m')
        if twl: r='t'
        N['hrs'].append(dict(h=h,tot=tot,low=N['low'][i],mid=N['mid'][i],high=N['high'][i],see=N['see'][i],tr=N['tr'][i],rh=N['rh'][i],t=N['t'][i],td=round(td),sp=sp,dew=dc,w=N['w'][i],g=N['g'][i],mal=mal,sal=sal,r=r,twl=twl))
    # best window: longest run of Go hours with M42 >= 30 deg (mid-hour altitude)
    best=(0,0); i=0
    H=N['hrs']
    while i<12:
        if H[i]['r']=='g' and H[i]['sal']>=30:
            j=i
            while j<12 and H[j]['r']=='g' and H[j]['sal']>=30: j+=1
            if j-i>best[1]-best[0]: best=(i,j)
            i=j
        else: i+=1
    N['best']=best
    N['go_h']=sum(1 for x in H if x['r']=='g'); N['fair_h']=sum(1 for x in H if x['r']=='m')
    N['avg_cloud']=round(sum(x['tot'] for x in H[:11])/11)
    ng=N['go_h']
    N['verdict']=('g','Excellent') if ng>=9 else (('g','Good') if ng>=5 else (('m','Fair') if ng+N['fair_h']>=5 else ('n','Poor')))
    return N
def best_txt(N):
    a,b=N['best']
    if b<=a: return None
    return f"{hlabel(HOURS[a])} – {hlabel(HOURS[b-1]+1)}"
def fmt_min(m):
    m%=1440; h=m//60; mi=m%60; return f"{h%12 or 12}:{mi:02d} {'AM' if h<12 else 'PM'}"
def moon_svg(illum,waxing,sz=34):
    r=sz/2-1.5; c=sz/2; k=min(max(illum/100,0),1)
    dark='rgba(163,180,197,.16)' if not RED else '#2A0000'; lit='#EEF3F8' if not RED else '#FF0000'; ln='rgba(255,255,255,.28)' if not RED else '#7A0000'
    s=f'<svg width="{sz}" height="{sz}" viewBox="0 0 {sz} {sz}"><circle cx="{c}" cy="{c}" r="{r}" fill="{dark}" stroke="{ln}" stroke-width="1"/>'
    if k>0.004:
        rx=abs(1-2*k)*r
        if waxing: # lit on right: right semicircle top->bottom clockwise (sweep1); terminator bottom->top
            sw2=1 if k>.5 else 0
            d=f'M{c},{c-r} A{r},{r} 0 0 1 {c},{c+r} A{rx},{r} 0 0 {sw2} {c},{c-r}z'
        else:
            sw2=0 if k>.5 else 1
            d=f'M{c},{c-r} A{r},{r} 0 0 0 {c},{c+r} A{rx},{r} 0 0 {sw2} {c},{c-r}z'
        s+=f'<path d="{d}" fill="{lit}"/>'
    return s+'</svg>'
def phase_name(illum,waxing):
    if illum<1: return 'new moon'
    if illum<45: return ('waxing' if waxing else 'waning')+' crescent'
    if illum<55: return 'first quarter' if waxing else 'last quarter'
    if illum<99: return ('waxing' if waxing else 'waning')+' gibbous'
    return 'full moon'
SITE=dict(name='Dark Site, ME',lat='44.91° N',lon='69.63° W',party='Orion party',bortle=3)
