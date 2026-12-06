#!/usr/bin/env python3
"""Star Party Sky Checker mockups (design only). `python3 sky.py [--red]` -> sky_windows[_red].html, sky_iphone[_red].html (+ sky_moonup[_red].html state crop)."""
from common import *
TONIGHT=prep('12-6'); OUT=[prep(k) for k in ['12-7','12-8','12-9']]; MOONUP=prep('12-16')
A=TONIGHT['A']
DAYS=[TONIGHT]+OUT
def dlabel(N): return ('Tonight' if N['tag'] else f"{N['dow']} {N['dn']}")
def mini_strip(N,h=14,gap=2):
    return f'<div class="ms" style="height:{h}px;gap:{gap}px">'+''.join(f'<i class="rt{rate_cls(x["r"])}"></i>' for x in N['hrs'])+'</div>'
def verdict_pill(N):
    r,t=N['verdict']; return f'<span class="vp rt{rate_cls(r)}"><span class="rdot">{ic(RICON[r])}</span>{t}</span>'
def moon_line(N):
    a=N['A']
    if a['moon_alt_dusk']>0: return f"Up at dusk · sets {a['moon_set']}"
    return f"Rises {a['moon_rise']}" + (' · after dawn' if a['moon_rise_min']>a['dawn_min'] else '')
def moon_spark(N,w=120,h=30):
    xs=lambda i:(i+.5)/12*w; ys=lambda a:h-3-max(a,0)/90*(h-8)
    pts=' '.join(f'{xs(i):.1f},{ys(a):.1f}' for i,a in enumerate(N['A']['moon_alt']))
    up=any(a>0 for a in N['A']['moon_alt'])
    s=f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="overflow:visible"><line x1="0" x2="{w}" y1="{h-3}" y2="{h-3}" style="stroke:var(--line2)" stroke-width="1" stroke-dasharray="2 3"/>'
    if up: s+=f'<polyline points="{pts}" fill="none" style="stroke:var(--ink)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    else:  s+=f'<text x="{w/2}" y="{h-9}" text-anchor="middle" style="fill:var(--ink3)" font-size="10" font-weight="600">below horizon all night</text>'
    return s+'</svg>'
def dark_bar(N):
    a=N['A']; lo,hi=a['sunset_min'],a['sunrise_min']; span=hi-lo
    p=lambda m:(m-lo)/span*100
    d0,d1=p(a['dusk_min']),p(a['dawn_min'])
    return (f'<div class="dbar"><i style="left:0;width:{d0:.1f}%;background:repeating-linear-gradient(135deg,var(--line2) 0 3px,transparent 3px 6px)"></i>'
            f'<i style="left:{d0:.1f}%;width:{d1-d0:.1f}%;background:var(--acc)"></i>'
            f'<i style="left:{d1:.1f}%;width:{100-d1:.1f}%;background:repeating-linear-gradient(135deg,var(--line2) 0 3px,transparent 3px 6px)"></i></div>')
# ================= WINDOWS =================
def cell(txt,cls='',extra=''): return f'<div class="c {cls}"{extra}>{txt}</div>'
def grid_html(N,best_overlay=True):
    H=N['hrs']
    def row(label,icon,unit,fn,kind='',h=None):
        cells=''.join(cell(*fn(x),extra='') if not x['twl'] else cell(*fn(x)).replace('class="c ','class="c tw ',1) for x in H)
        st=f' style="--rh:{h}px"' if h else ''
        return f'<div class="gr {kind}"{st}><div class="rl">{ic(icon) if icon else ""}<span>{label}</span><small>{unit}</small></div>{cells}</div>'
    hd=''.join(f'<div class="c hc{" tw" if x["twl"] else ""}"><b>{hlabel(x["h"])}</b>{"<em>dawn "+A["dawn"].replace(" AM","")+"</em>" if x["twl"] else ""}</div>' for x in H)
    rows=f'<div class="gr hd"><div class="rl"></div>{hd}</div>'
    # rating
    rc=''.join(f'<div class="c rr{" tw" if x["twl"] else ""}"><span class="rt{rate_cls(x["r"])}"><span class="rpill">{ic(RICON[x["r"]])}<b>{ {"g":"GO","m":"FAIR","n":"NO","t":"TWL"}[x["r"]] }</b></span></span></div>' for x in H)
    rows+=f'<div class="gr rate"><div class="rl" style="color:var(--ink);font-weight:750">{ic("check")}<span>Go / no-go</span></div>{rc}</div>'
    rows+=row('Cloud total','cloud','%',lambda x:(x['tot'],'t'+cloud_cls(x['tot'])),kind='gs')
    rows+=row('Low','', '%',lambda x:(x['low'],'t'+cloud_cls(x['low'])+' soft'),kind='sub')
    rows+=row('Mid','', '%',lambda x:(x['mid'],'t'+cloud_cls(x['mid'])+' soft'),kind='sub')
    rows+=row('High','', '%',lambda x:(x['high'],'t'+cloud_cls(x['high'])+' soft'),kind='sub')
    rows+=row('Seeing','eye','1–5',lambda x:(x['see'],'t'+see_cls(x['see'])),kind='gs')
    rows+=row('Transparency','sparkle','1–5',lambda x:(x['tr'],'t'+tr_cls(x['tr'])))
    rows+=row('Humidity','drop','%',lambda x:(x['rh'],'t'+rh_cls(x['rh'])),kind='gs')
    def dewf(x):
        c=x['dew']; ico=ic('drop',2.4) if c!='g' else ''
        return (f'<span class="dw">{ico}{x["td"]}°</span>', ('t'+c) if c!='g' else 'nt')
    rows+=row('Dew point','drop','°F',dewf)
    rows+=row('Wind / gust','wind','mph',lambda x:(f'{x["w"]}<span class="gs2">/{x["g"]}</span>','t'+wind_cls(x['w'],x['g'])),kind='gs')
    rows+=row('Temperature','thermo','°F',lambda x:(f'{x["t"]}°','nt'))
    rows+=row('Moon altitude','moon','°',lambda x:((f'{round(x["mal"])}°','nt mal') if x['mal']>0 else ('–','nt dim')),kind='gs')
    rows+=row('M42 altitude','target','°',lambda x:((f'{round(x["sal"])}°','ta') if x['sal']>=30 else ((f'{round(x["sal"])}°','nt') if x['sal']>0 else ('–','nt dim'))))
    ov=''
    a,b=N['best']
    if best_overlay and b>a:
        ov=f'<div class="bestov" style="left:calc(130px + (100% - 130px) * {a}/12 - 2px);width:calc((100% - 130px) * {b-a}/12 + 3px)"><span>{ic("star",2)}Best · {best_txt(N)}</span></div>'
    return f'<div class="gw"><div class="gi">{ov}{rows}</div></div>'
def win_page(N=TONIGHT, title_extra='', tabs=True):
    nav=[('moon','Tonight',''),('cloud','Sky','on'),('vote','Vote',''),('live','Live','bdg'),('array','Telescopes / Array',''),('quality','Quality','off'),('calib','Calibration',''),('masters','Masters',''),('archive','Archive','off'),('chat','Chat',''),('gallery','Gallery','off')]
    ni=''
    for i,l,st in nav:
        extra=''
        if st=='bdg': extra='<span class="bdg" style="background:var(--live);min-width:auto;height:18px;border-radius:5px;font-size:9.5px;letter-spacing:.06em;padding:0 5px">LIVE</span>'
        if st=='off': extra='<span class="soon">Soon</span>'
        ni+=f'<div class="ni {"on" if st=="on" else ("off" if st=="off" else "")}">{ic(i)}<span>{l}</span>{extra}</div>'
    A=N['A']
    b=best_txt(N); bh=N['best'][1]-N['best'][0]
    k1=(f'<div class="kvi bestk"><div class="k">{ic("check")}Best window{" tonight" if N["tag"] else ""}</div><div class="v" style="color:var(--go-t)">{b}</div>{mini_strip(N,7,2)}<div class="s" style="margin-top:6px">{bh} h clear &amp; steady · M42 above 30°</div></div>')
    k2=(f'<div class="kvi"><div class="k">{ic("moon")}Astronomical darkness</div><div class="v">{int(A["dark_h"])}<small>h</small> {round((A["dark_h"]%1)*60):02d}<small>m</small></div>{dark_bar(N)}<div class="s" style="margin-top:6px;display:flex;justify-content:space-between"><span>dusk {A["dusk"]}</span><span>dawn {A["dawn"]}</span></div></div>')
    k3=(f'<div class="kvi"><div class="k">{ic("moon")}Moon</div><div style="display:flex;align-items:center;gap:10px;margin-top:3px">{moon_svg(A["illum"],A["waxing"],34)}<div><div class="v" style="margin:0">{A["illum"]:.0f}<small>% · {phase_name(A["illum"],A["waxing"])}</small></div></div></div><div class="s" style="margin-top:5px">{moon_line(N)}</div></div>')
    k4=(f'<div class="kvi"><div class="k">{ic("pin")}Party site</div><div class="v" style="display:flex;align-items:center;gap:8px;font-size:19px">{SITE["name"]}{bchip(SITE["bortle"],"md")}</div><div class="s" style="margin-top:6px">{SITE["lat"]} · {SITE["lon"]} · Orion party</div><div class="s">Host sets the site · all members see it</div></div>')
    tdays=DAYS if N is TONIGHT else [N]
    tabsh=''.join(f'<div class="{"on" if i==0 else ""}">{ic(RICON[d["verdict"][0]],2.6)}<span>{dlabel(d)}</span>{("<em>"+d["dow"]+" "+str(d["dn"])+"</em>") if d["tag"] else ""}</div>' if i==0 else f'<div>{ic(RICON[d["verdict"][0]],2.6)}<span>{dlabel(d)}</span></div>' for i,d in enumerate(tdays))
    nights=''
    for d in OUT:
        bt=best_txt(d)
        nights+=(f'<div class="glass nc"><div class="nh"><b>{d["dow"]} {d["dn"]}</b>{verdict_pill(d)}</div>{mini_strip(d)}'
                 f'<div class="nl"><span>Cloud avg</span><b>{d["avg_cloud"]}%</b></div><div class="nl"><span>Best</span><b>{bt if bt else "none"}</b></div><div class="nl"><span>Moon</span><b>{d["A"]["illum"]:.0f}%{" · new" if d["A"]["illum"]<1 else ""}</b></div></div>')
    legend=(f'<div class="glass lg"><div class="lbl" style="margin-bottom:5px">How it is rated</div>'
            f'<div class="lr">{rdot("g")}<span><b>Go</b> cloud ≤ 20%, wind ≤ 10 mph</span></div>'
            f'<div class="lr">{rdot("m")}<span><b>Fair</b> cloud 21–50%, gusts, dew, moon</span></div>'
            f'<div class="lr">{rdot("n")}<span><b>No-go</b> cloud &gt; 50%, wind &gt; 20 mph</span></div>'
            f'<div class="lr">{rdot("t")}<span><b>Twilight</b> sun above −18°</span></div></div>')
    content=f'''
<div class="phd"><div class="tt"><div class="h2">Sky Checker<span class="chip sm" style="margin-left:2px">{ic("pin",2)}{SITE["name"]}</span></div><div class="sub">Orion party · {SITE["lat"]} {SITE["lon"]} · forecast updated 3:00 PM</div></div>
<div class="acts"><span class="hb">{ic("target")}M42 altitude<span class="mtg"></span></span><span class="hb">{ic("thermo")}°F · mph</span><div class="btn s" style="height:36px;padding:0 14px;font-size:13px">{ic("refresh",2)}Refresh</div></div></div>
<div class="kprow">{k1}{k2}{k3}{k4}</div>
<div class="cols"><div class="glass gcard"><div class="gtabs"><div class="tabs5">{tabsh}</div><span class="gleg"><span class="lg1">{rdot("g")}Go</span><span class="lg1">{rdot("m")}Fair</span><span class="lg1">{rdot("n")}No-go</span></span></div>
{grid_html(N)}
<div class="gfoot"><span>Rating = worst of cloud, transparency and wind; seeing, dew and moon cap it at Fair. Drop icon = dew risk{' (amber watch, red high)' if not RED else ''}. M42 shaded above 30°.</span><span>Source: TBD</span></div></div>
<div class="rcol"><div class="lbl" style="padding:0 2px">Next nights</div>{nights}{legend}</div></div>'''
    css=open('src/phase1.css').read()
    page_css=WIN_CSS
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}{RCSS}{BCSS}{page_css}</style></head><body class="{CLS}">{SVGDEF}
<div class="win"><div class="bgimg" style="background-image:url(assets/bg_app_starfield@3x.jpg)"></div><div class="bgscrim"></div>
<div class="tbar"><span class="mk">{ic("star",2)}</span>Star Party<span class="sp"></span><span class="dots"><i></i><i></i><i></i></span></div>
<div class="side"><div class="brand"><div class="bm">{ic("star",2)}</div><div><b>Star Party</b><span>Host app</span></div></div>
<div class="pty"><div class="th img" style="background-image:url(assets/m42.jpg);background-size:cover"></div><div><div class="a">Orion</div><div class="b">M42 · 8 online</div></div><span class="chev">{ic("chevd")}</span></div>
<div class="nav">{ni}</div>
<div class="sfoot"><div class="nv"><i></i>Night vision<span class="tg"></span></div><div class="me">{av(RIGS[0],30)}<div><div class="t">Justin</div><div class="s">Host · ASI2600MC</div></div></div></div></div>
<div class="main">{content}</div></div></body></html>'''
WIN_CSS="""
.main{padding:14px 18px 16px;display:flex;flex-direction:column;gap:12px}
.phd{height:48px;align-items:center;flex:none}.h2{margin-top:0}
.kprow{display:flex;gap:12px;flex:none}.kprow .kvi{flex:1;padding:10px 14px 11px;min-width:0}
.cols{display:flex;gap:14px;flex:1;min-height:0}
.gcard{flex:1;min-width:0;padding:10px 14px 8px;display:flex;flex-direction:column}
.rcol{width:196px;flex:none;display:flex;flex-direction:column;gap:8px}
.gtabs{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.gtabs .tabs5{padding:3px;border-radius:14px}.gtabs .tabs5 div{height:30px;font-size:12.5px;padding:0 11px;border-radius:11px}.gtabs .tabs5 svg{width:13px;height:13px}
.gtabs .tabs5 em{font-style:normal;font-size:10.5px;opacity:.7;font-weight:600}
.gleg{display:flex;gap:12px;font-size:11.5px;font-weight:650;color:var(--ink2)}.lg1{display:flex;align-items:center;gap:5px}.lg1 .rdot{width:18px;height:18px}.lg1 .rdot svg{width:11px;height:11px}
.gw{position:relative;flex:1;display:flex;flex-direction:column;justify-content:space-between}.gi{position:relative;display:flex;flex-direction:column}
.gr{display:grid;grid-template-columns:128px repeat(12,minmax(0,1fr));gap:2px;margin-top:2px;align-items:stretch}
.gr.gs{margin-top:7px}
.gr .rl{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:650;color:var(--ink2);white-space:nowrap;min-width:0}
.gr .rl svg{width:13px;height:13px;color:var(--ink3);flex:none}
.gr .rl small{font-size:10px;color:var(--ink3);font-weight:650;margin-left:auto;padding-right:6px;letter-spacing:.02em}
.gr.sub .rl{padding-left:19px;color:var(--ink3);font-weight:600}
.gr .c{height:26px;border-radius:7px;display:grid;place-items:center;font-size:12.5px;font-weight:700;position:relative}
.gr.sub .c{height:23px;font-size:12px;font-weight:650}
.gr .c.soft{opacity:.78}
.gr .c.nt{background:rgba(255,255,255,.035);color:var(--ink2)}.red .gr .c.nt{background:transparent;box-shadow:inset 0 0 0 1px #2A0000;color:#FF0000}
.gr .c.dim{color:var(--ink3);background:transparent;font-weight:500}.red .gr .c.dim{color:#7A0000;box-shadow:none}
.gr .c.mal{color:var(--ink)}
.gr .c.ta{background:rgba(98,214,190,.22);color:var(--acc);box-shadow:inset 0 0 0 1px rgba(98,214,190,.45)}.red .gr .c.ta{background:#3E0000;color:#FF0000;box-shadow:inset 0 0 0 1px #A00000}
.gr .c.tw{opacity:.5;background-image:repeating-linear-gradient(135deg,rgba(255,255,255,.07) 0 3px,transparent 3px 7px)}
.red .gr .c.tw{opacity:1;background-image:repeating-linear-gradient(135deg,#2A0000 0 3px,transparent 3px 7px)}
.gr.hd .c{height:30px;font-size:11px;color:var(--ink3);font-weight:700;background:none;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:0;line-height:13px}
.gr.hd .c em{font-style:normal;font-size:8.5px;font-weight:650;color:var(--ink3);letter-spacing:.02em;line-height:9px}
.gr.hd .c.tw{background-image:none;opacity:.7}
.gr.rate .c{height:34px;background:none}
.rpill{display:inline-flex;align-items:center;justify-content:center;gap:3px;width:100%;height:32px;border-radius:9px;color:var(--rc);background:var(--rbg);border:1.5px solid var(--rbd);font-size:10.5px;font-weight:800;letter-spacing:.04em}
.rpill svg{width:12px;height:12px;stroke-width:2.8}
.rt.n .rpill{border-style:dashed}
.rr{display:block!important}.rr .rt{display:block}
.rr.tw{background-image:none!important;opacity:.6}
.dw{display:inline-flex;align-items:center;gap:2px}.dw svg{width:10px;height:10px}
.gs2{font-size:10px;font-weight:600;opacity:.75;margin-left:1px}
.gfoot span:last-child{white-space:nowrap}.gfoot{margin-top:auto;padding-top:8px;display:flex;justify-content:space-between;gap:12px;font-size:10.5px;color:var(--ink3);font-weight:550;line-height:14px}
.bestov{position:absolute;top:33px;bottom:-3px;border:1.5px solid var(--pri);border-radius:11px;z-index:2;pointer-events:none;box-shadow:0 0 18px rgba(242,166,94,.22)}
.red .bestov{box-shadow:none;border-color:#FF0000}
.bestov span{position:absolute;bottom:-1px;left:50%;transform:translate(-50%,50%);display:flex;align-items:center;gap:5px;height:20px;padding:0 10px;border-radius:10px;background:var(--pri);color:var(--pri-ink);font-size:10.5px;font-weight:800;letter-spacing:.03em;white-space:nowrap;box-shadow:0 4px 12px rgba(0,0,0,.5)}.bestov span svg{width:11px;height:11px}.red .bestov span{background:#FF0000;color:#000}
.bestk{box-shadow:inset 0 0 0 1px var(--go-bd),var(--hl)!important}
.ms{display:flex}.ms i{flex:1;height:100%;border-radius:3px;background:var(--rbg);box-shadow:inset 0 0 0 1px var(--rbd)}
.rt.t.rt i,.ms i.t{background:transparent}
.dbar{position:relative;height:7px;margin-top:8px;border-radius:3px;overflow:hidden;background:var(--track)}.dbar i{position:absolute;top:0;bottom:0}
.mtg{width:30px;height:18px;border-radius:9px;background:var(--acc);position:relative;margin-left:2px}.mtg::after{content:"";position:absolute;top:2px;right:2px;width:14px;height:14px;border-radius:7px;background:#fff}
.red .mtg{background:#FF0000}.red .mtg::after{background:#000}
.nc{padding:9px 12px 8px;display:flex;flex-direction:column;gap:4px;border-radius:14px}
.nh{display:flex;align-items:center;justify-content:space-between;font-size:13px;margin-bottom:2px}
.vp{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:750;color:var(--rc)}.vp .rdot{width:19px;height:19px}.vp .rdot svg{width:11px;height:11px}
.red .vp{color:#FF0000}
.nl{display:flex;justify-content:space-between;font-size:11px;color:var(--ink3);font-weight:600;line-height:14px}.nl b{color:var(--ink);font-weight:700;font-size:11px}
.lg{padding:10px 12px;margin-top:auto;border-radius:14px}
.lr{display:flex;gap:8px;align-items:flex-start;font-size:10.5px;line-height:13px;color:var(--ink3);font-weight:550;padding:3px 0}.lr b{color:var(--ink);font-weight:700}.lr .rdot{width:18px;height:18px;margin-top:0}.lr .rdot svg{width:10px;height:10px}
"""
# ================= IPHONE =================
def alt_chart(N,W=326,H=118):
    A=N['A']; pl,pr,pt,pb=26,6,8,20; iw=W-pl-pr; ih=H-pt-pb
    X=lambda t:pl+t/12*iw; Y=lambda a:pt+ih-min(max(a,0),60)/60*ih
    s=f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="display:block">'
    dawn_i=(A['dawn_min']-18*60)/60
    s+=f'<rect x="{X(dawn_i):.1f}" y="{pt}" width="{X(12)-X(dawn_i):.1f}" height="{ih}" style="fill:var(--line2)" opacity=".28"/>'
    a,b=N['best']
    if b>a: s+=f'<rect x="{X(a):.1f}" y="{pt}" width="{X(b)-X(a):.1f}" height="{ih}" rx="6" style="fill:var(--pri)" opacity=".10"/><rect x="{X(a):.1f}" y="{pt}" width="{X(b)-X(a):.1f}" height="{ih}" rx="6" fill="none" style="stroke:var(--pri)" stroke-width="1.3"/>'
    for v in (0,30,60): s+=f'<line x1="{pl}" x2="{W-pr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" style="stroke:{"var(--pri)" if v==30 else "var(--line)"}" stroke-width="1" {"stroke-dasharray=\"4 3\"" if v==30 else ""}/><text x="{pl-5}" y="{Y(v)+3.5:.1f}" text-anchor="end" font-size="9.5" font-weight="650" style="fill:{"var(--pri)" if v==30 else "var(--ink3)"}">{v}°</text>'
    pts=[(X(i+.5),Y(x['sal'])) for i,x in enumerate(N['hrs'])]
    # area above 30
    s+='<polyline points="'+' '.join(f'{x:.1f},{y:.1f}' for x,y in pts)+'" fill="none" style="stroke:var(--acc)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
    mp=[(X(i+.5),Y(x['mal'])) for i,x in enumerate(N['hrs'])]
    if any(x['mal']>0 for x in N['hrs']): s+='<polyline points="'+' '.join(f'{x:.1f},{y:.1f}' for x,y in mp)+'" fill="none" style="stroke:var(--ink)" stroke-width="1.6" stroke-dasharray="4 3"/>'
    for i,l in [(0,'6P'),(3,'9P'),(6,'12A'),(9,'3A'),(12,'6A')]: s+=f'<text x="{X(i):.1f}" y="{H-5}" text-anchor="middle" font-size="9.5" font-weight="650" style="fill:var(--ink3)">{l}</text>'
    return s+'</svg>'
def m42_times(N):
    a=[x['sal'] for x in N['hrs']]; up=[i for i,v in enumerate(a) if v>=30]
    if not up: return None
    i0,i1=up[0],up[-1]
    def cross(i,j):  # linear interpolation between mid-hour samples i and j (hours)
        t=(30-a[i])/(a[j]-a[i]); return 18+i+.5+t*(j-i)
    t0=cross(i0-1,i0); t1=cross(i1,i1+1)
    def f(t):
        m=int(round(t*60))%1440; h=m//60; return f"{h%12 or 12}:{m%60:02d} {'AM' if h<12 else 'PM'}"
    k=max(range(12),key=lambda i:a[i]); return f(t0),f(t1),round(a[k]),hlabel(HOURS[k])
def phone_page(N=TONIGHT):
    A=N['A']; H=N['hrs']
    sb=A_SB
    # hourly table
    def cellp(t,cls='',tw=False): return f'<div class="pc {cls}{" tw" if tw else ""}">{t}</div>'
    hdr1='<div class="pg g1"><div></div><div></div><div class="gh" style="grid-column:3/7">Cloud %</div><div class="gh" style="grid-column:7/9">Sky 1–5</div><div class="gh" style="grid-column:9/11">Moisture</div><div class="gh" style="grid-column:11/13">Wind · °F</div></div>'
    hdr2='<div class="pg g2">'+''.join(f'<div class="ch2">{t}</div>' for t in ['Time','','Total','Low','Mid','High','See','Trn','RH','Dew','mph','°F'])+'</div>'
    rows=''
    for x in H:
        tw=x['twl']
        dew=(f'<span class="dwp">{ic("drop",2.6)}</span>' if x['dew']!='g' else '')+f'{x["td"]}°'
        rows+='<div class="pg pr">'+f'<div class="pc tm2{" tw" if tw else ""}">{hlabel(x["h"]).replace(" ","<small>")+"</small>"}</div>'
        rows+=f'<div class="pc rr2{" tw" if tw else ""}">{rdot(x["r"])}</div>'
        rows+=cellp(x['tot'],'t'+cloud_cls(x['tot']),tw)+cellp(x['low'],'t'+cloud_cls(x['low'])+' soft',tw)+cellp(x['mid'],'t'+cloud_cls(x['mid'])+' soft',tw)+cellp(x['high'],'t'+cloud_cls(x['high'])+' soft',tw)
        rows+=cellp(x['see'],'t'+see_cls(x['see']),tw)+cellp(x['tr'],'t'+tr_cls(x['tr']),tw)+cellp(x['rh'],'t'+rh_cls(x['rh']),tw)
        rows+=cellp(dew,('t'+x['dew']) if x['dew']!='g' else 'nt',tw)
        rows+=cellp(f'{x["w"]}<small class="gu">g{x["g"]}</small>','t'+wind_cls(x['w'],x['g']),tw)+cellp(f'{x["t"]}°','nt',tw)+'</div>'
    bt=best_txt(N); bh=N['best'][1]-N['best'][0]
    tabs='<div class="seg dseg">'+''.join(f'<div class="{"on" if i==0 else ""}"><span class="dl">{dlabel(d)}</span><span class="dv">{ic(RICON[d["verdict"][0]],2.6)}{d["verdict"][1]}</span></div>' for i,d in enumerate(DAYS))+'</div>'
    nights=''
    for d in OUT:
        b=best_txt(d)
        nights+=(f'<div class="nrow"><div class="row" style="gap:8px;align-items:baseline"><b style="font-size:15px">{d["dow"]} {d["dn"]}</b><span class="grow"></span>{verdict_pill(d)}</div>{mini_strip(d,12,2)}'
                 f'<div class="row t3" style="margin-top:6px;gap:0;justify-content:space-between"><span>Cloud avg <b style="color:var(--ink)">{d["avg_cloud"]}%</b></span><span>Best <b style="color:var(--ink)">{b if b else "none"}</b></span><span>Moon <b style="color:var(--ink)">{d["A"]["illum"]:.0f}%</b></span></div></div>')
    dew_hrs=[hlabel(x['h']) for x in H if x['dew']!='g']
    body=f'''
<div class="tb"><div class="bk">{ic("back")}Tonight</div><div class="tbr"><div class="ibtn">{ic("refresh",2)}</div><div class="ibtn">{ic("dots")}</div></div></div>
<div class="hd"><div class="kick">Orion party · Sky</div><div class="h1">Sky Checker</div><div class="sub" style="font-size:14px;line-height:19px;margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">{SITE["name"]} {bchip(SITE["bortle"],"sm")} <span>{SITE["lat"]} {SITE["lon"]}</span></div></div>
<div class="body" style="margin-top:14px">
{tabs}
<div class="hero rt"><span class="rdot big">{ic("check")}</span><div class="grow"><div class="hk">Best tonight</div><div class="hv">{bt}</div><div class="t2" style="margin-top:2px">{bh} h clear and steady · M42 above 30°</div></div></div>
<div class="card sumc" style="margin-top:10px;padding:4px 16px">
 <div class="srow">{ic("moon")}<span class="sl">Darkness</span><span class="sv" style="white-space:nowrap">{A["dusk"]} – {A["dawn"]}</span></div>
 <div class="srow">{moon_svg(A["illum"],A["waxing"],22)}<span class="sl">Moon</span><span class="sv">{A["illum"]:.0f}% · {phase_name(A["illum"],A["waxing"])}</span></div>
 <div class="srow sub2"><span class="sl" style="margin-left:34px">{moon_line(N)}</span></div>
 <div class="srow">{ic("cloud")}<span class="sl">Average cloud</span><span class="sv">{N["avg_cloud"]}%</span></div>
</div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">M42 altitude</div><span class="t3"><b style="color:var(--acc)">M42</b> · best window outlined</span></div>
<div class="card" style="margin-top:8px;padding:10px 8px 6px">{alt_chart(N)}<div class="t3" style="padding:2px 8px 4px">Above 30° from {m42_times(N)[0]} to {m42_times(N)[1]} · peaks {m42_times(N)[2]}°{" · moon below the horizon all night" if not any(x["mal"]>0 for x in H) else ""}</div></div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Hour by hour</div><span class="t3">Sun 6 → Mon 7</span></div>
<div class="card" style="margin-top:8px;padding:8px 8px 8px">{hdr1}{hdr2}{rows}
<div class="pfoot"><span class="lg1">{rdot("g")}Go</span><span class="lg1">{rdot("m")}Fair</span><span class="lg1">{rdot("n")}No-go</span><span class="lg1">{rdot("t")}Twilight</span></div></div>
<div class="ban warn" style="margin-top:12px;padding:11px 12px"><div class="bi">{ic("drop")}</div><div><div class="bt" style="font-size:14.5px">Dew watch</div><div class="bb" style="font-size:13px;line-height:18px">Humidity is high around {dew_hrs[0]}–{dew_hrs[1]} and again after {dew_hrs[2]}. Have the dew heater on.</div></div></div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Next nights</div><span class="t3">Tap a night for the full grid</span></div>
<div class="card" style="margin-top:8px;padding:4px 14px">{nights}</div>
<div class="t3" style="margin:12px 4px 0;line-height:16px">Rating = worst of cloud, transparency and wind; seeing, dew and moon cap it at Fair. Forecast source: TBD · updated 3:00 PM · °F · mph.</div>
<div style="height:60px"></div></div><div class="hi"></div>'''
    css=open('src/v5_phone.css').read()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}{RCSS}{BCSS}{PH_CSS}</style></head><body class="{CLS}">{SVGDEF}
<div class="ph"><div class="bgimg" style="background-image:url(assets/bg_app_starfield@3x.jpg);background-size:cover;background-repeat:repeat-y"></div><div class="bgscrim" style="background:linear-gradient(180deg,rgba(3,6,11,.30) 0%,rgba(3,6,11,.62) 12%,rgba(3,6,11,.84) 40%,rgba(3,6,11,.92) 100%)"></div>{sb}{body}</div></body></html>'''
A_SB='<div class="sb"><span>9:41</span><span class="ic"><svg width="18" height="12" viewBox="0 0 18 12"><rect x="0" y="8" width="3" height="4" rx="1" fill="currentColor"/><rect x="5" y="5.5" width="3" height="6.5" rx="1" fill="currentColor"/><rect x="10" y="3" width="3" height="9" rx="1" fill="currentColor"/><rect x="15" y="0" width="3" height="12" rx="1" fill="currentColor"/></svg><svg width="27" height="13" viewBox="0 0 27 13"><rect x=".5" y=".5" width="23" height="12" rx="3.5" stroke="currentColor" opacity=".4" fill="none"/><rect x="2.5" y="2.5" width="17" height="8" rx="2" fill="currentColor"/></svg></span></div>'
PH_CSS="""
.red{--glass:#0A0000;--glass2:#140000;--hair:#4D0000;--hl:none}.red .card,.red .kvi,.red .seg,.red .glass{background:#0A0000!important;border-color:#4D0000!important;box-shadow:none!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important}.red .hostt{color:#FF0000!important;border-color:#7A0000!important}.red .hdot{background:#FF0000!important;border-color:#000!important}
.red .bgimg,.red .bgscrim{display:none}.red .ph{background:#000!important}.red .av{filter:url(#redify)}
html,body{height:auto!important;overflow:visible!important}
.ph{height:auto!important;min-height:844px;padding-bottom:0}.hi{position:absolute}
.seg.dseg{padding:3px;border-radius:16px}.dseg div{height:50px;flex-direction:column;gap:1px;font-size:13px;line-height:15px}
.dseg .dl{font-weight:700}.dseg .dv{display:flex;align-items:center;gap:3px;font-size:10.5px;font-weight:700;color:var(--ink3)}.dseg .dv svg{width:10px;height:10px}
.dseg .on .dl{color:var(--pri)}.dseg .on{background:rgba(242,166,94,.16)!important;border:1px solid rgba(242,166,94,.35)!important}
.red .dseg .on{background:#1F0000!important;border:1.5px solid #FF0000!important}
.hero{display:flex;gap:14px;align-items:center;margin-top:10px;padding:14px 16px;border-radius:20px;background:linear-gradient(180deg,var(--rbg),rgba(13,24,35,.78));border:1.5px solid var(--rbd);box-shadow:var(--hl)}
.red .hero{background:#140000}
.rdot.big{width:44px;height:44px;border-width:2px}.rdot.big svg{width:24px;height:24px}
.hk{font-size:11.5px;font-weight:750;letter-spacing:.1em;text-transform:uppercase;color:var(--ink3)}
.hv{font-size:25px;font-weight:780;letter-spacing:-.02em;line-height:30px}
.srow{display:flex;align-items:center;gap:12px;height:40px;border-top:1px solid var(--line)}.srow:first-child{border-top:0}
.srow svg{width:22px;height:22px;color:var(--ink3);flex:none}.srow .sl{font-size:14px;color:var(--ink2);font-weight:600}.srow .sv{margin-left:auto;font-size:14px;font-weight:700;text-align:right}
.srow.sub2{height:22px;border-top:0;margin-top:-10px}.srow.sub2 .sl{font-size:12.5px;color:var(--ink3);font-weight:550}
.pg{display:grid;grid-template-columns:38px 24px 29px 24px 24px 24px 22px 22px 25px 29px 34px 25px;gap:2px;align-items:center}
.pg.g1{height:16px}.gh{font-size:9px;font-weight:750;letter-spacing:.08em;text-transform:uppercase;color:var(--ink3);text-align:center;border-bottom:1px solid var(--line);padding-bottom:2px;line-height:12px}
.pg.g2{height:20px}.ch2{font-size:8px;font-weight:750;letter-spacing:.02em;text-transform:uppercase;color:var(--ink3);text-align:center;white-space:nowrap;overflow:visible}
.ch2:first-child{text-align:left}
.pg.pr{margin-top:2px}
.pc{height:30px;border-radius:6px;display:grid;place-items:center;font-size:11.5px;font-weight:700;position:relative;line-height:11px}
.pc.soft{opacity:.8}.pc.nt{background:rgba(255,255,255,.035);color:var(--ink2)}.red .pc.nt{background:transparent;box-shadow:inset 0 0 0 1px #2A0000;color:#FF0000}
.pc.tw{opacity:.55}.pc.tw.nt{opacity:.55}
.pc.tm2{background:none;justify-items:start;font-size:12px;font-weight:700;color:var(--ink);text-align:left;line-height:12px}.pc.tm2 small{display:block;font-size:9px;color:var(--ink3);font-weight:650}
.pc.rr2{background:none}.pc.rr2 .rdot{width:21px;height:21px}.pc.rr2 .rdot svg{width:12px;height:12px}
.pc small.gu{display:block;font-size:8.5px;font-weight:600;opacity:.8;margin-top:1px}
.dwp{position:absolute;left:2px;top:2px;display:block}.dwp svg{width:7px;height:7px}
.pfoot{display:flex;gap:12px;justify-content:center;padding:10px 0 2px;font-size:11.5px;font-weight:650;color:var(--ink2)}
.lg1{display:flex;align-items:center;gap:5px}.lg1 .rdot{width:18px;height:18px}.lg1 .rdot svg{width:11px;height:11px}
.ms{display:flex}.ms i{flex:1;height:100%;border-radius:3px;background:var(--rbg);box-shadow:inset 0 0 0 1px var(--rbd)}
.vp{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:750;color:var(--rc)}.vp .rdot{width:20px;height:20px}.vp .rdot svg{width:11px;height:11px}.red .vp{color:#FF0000}
.nrow{padding:11px 0;border-top:1px solid var(--line)}.nrow:first-child{border-top:0}
.ban{border-radius:16px;display:flex;gap:12px;align-items:flex-start}
.ban.warn{background:var(--warn-bg);border:1.5px solid var(--warn-line)}.red .ban.warn{border-color:#7A0000}
.ban .bi{width:34px;height:34px;border-radius:11px;display:grid;place-items:center;flex:none;background:rgba(246,203,98,.16);color:var(--warn)}.red .ban .bi{background:#1F0000;color:#FF0000}.ban .bi svg{width:19px;height:19px}
.ban .bt{font-weight:700;color:var(--warn)}.ban .bb{color:var(--ink2);margin-top:2px}.red .ban .bt,.red .ban .bb{color:#FF0000}
"""
if __name__=='__main__':
    open(f'sky_windows{SFX}.html','w').write(win_page()); open(f'sky_iphone{SFX}.html','w').write(phone_page())
    open(f'sky_moonup{SFX}.html','w').write(win_page(MOONUP)); print('built sky',SFX)
