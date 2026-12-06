#!/usr/bin/env python3
"""Bortle chip in-context crop: bortle_chips_context[_red].png  (python3 ctx.py [--red])"""
from common import *
from bortle import GEAR,BR,SQM
import bortle
SQMV={'Sam':19.80,'Marco':21.40,'Leo':20.60}
SHORT={1:'Excellent',2:'Dark',3:'Rural',4:'Rural / sub.',5:'Suburban',6:'Bright sub.',7:'Sub / urban',8:'City',9:'Inner city'}
def srcico(r):
    n,st=BR[r['name']]
    return {'est':'','man':f'<span class="sg" title="manual">{ic("edit",2.4)}</span>','sqm':f'<span class="sg">{ic("gauge",2.4)}</span>'}[st]
def a_rows(names):
    out=''
    for nm in names:
        r=next(x for x in RIGS if x['name']==nm); f,e=r['cur']; n,st=BR[nm]
        host='<span class="hostt">HOST</span>' if r.get('host') else ''
        off=' style="opacity:.55"' if r['status']=='offline' else (' style="opacity:.82"' if r['status']=='idle' else '')
        out+=f'''<div class="ar"{off}><div class="c1">{av(r,32)}<div style="min-width:0"><div class="t1 ell" style="font-size:13.5px;display:flex;gap:6px;align-items:center">{r["name"]}{host}</div><div class="t3" style="display:flex;align-items:center;gap:6px">{bchip(n,"sm")}{srcico(r)}<span>{ago(r["age"])}</span></div></div></div>
<div class="c2">{status_chip(r["status"])}</div>
<div class="c3"><div style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:700">{fdot(f)}{f}<span class="mu" style="font-weight:600">{e} s</span></div><div class="t3">{r["tgt"]}</div></div>
<div class="c4">{upload_cell(r["up"])}</div>
<div class="c5"><div style="font-size:13px;font-weight:700"><span class="ok">{r["acc"]}</span> <span class="mu" style="font-weight:500">/</span> <span class="er">{r["rej"]}</span></div><div class="t3">{r["rate"]*100:.0f}% acc.</div></div>
<div class="c6"><div class="hh mu">{ic("up",2.2)}{r["h_up"]:.2f} h</div><div class="hh ok">{ic("check",2.4)}{r["h_acc"]:.2f} h</div></div></div>'''
    return out
def rig_card(nm):
    r=next(x for x in RIGS if x['name']==nm); n,st=BR[nm]
    lab={'est':'Estimated from location','man':'Set by member','sqm':f'SQM {SQMV.get(nm,SQM):.2f}'}[st]
    ic2={'est':'pin','man':'edit','sqm':'gauge'}[st]
    host='<span class="hostt">HOST</span>' if r.get('host') else ''
    return f'''<div class="glass rc"><div class="row3">{av(r,46)}<div class="grow" style="min-width:0"><div class="t1" style="font-size:15px;display:flex;gap:7px;align-items:center">{r["name"]}{host}</div><div class="t3" style="font-size:12px;margin-top:2px">{GEAR[nm]}</div></div>{status_chip(r["status"])}</div>
<div class="row3 rbt"><div class="bsk">{bchip(n,"md")}<div><div style="font-size:12.5px;font-weight:700;line-height:15px">Bortle {n}</div><div class="t3" style="display:flex;align-items:center;gap:4px"><span style="display:flex;width:11px">{ic(ic2,2.2)}</span>{lab}</div></div></div><span class="grow"></span><div style="text-align:right"><div style="font-size:13px;font-weight:700;color:var(--acc)">{r["h_acc"]:.2f} h</div><div class="t3">accepted</div></div></div></div>'''
def members_phone(names):
    out=''
    for nm in names:
        r=next(x for x in RIGS if x['name']==nm); n,st=BR[nm]
        host=' <span class="hostt">HOST</span>' if r.get('host') else ''
        dim=' style="opacity:.55"' if r['status']=='offline' else ''
        out+=f'<div class="mrow"{dim}>{av(r,40)}<div class="grow" style="min-width:0"><div class="t1 ell" style="font-size:15px">{nm}{host}</div><div class="t3" style="font-size:12px;margin-top:1px">{GEAR[nm]}</div></div><div style="text-align:right">{bchip(n,"md")}<div class="t3" style="font-size:10.5px;margin-top:3px;display:flex;justify-content:flex-end;gap:3px;align-items:center">{ {"est":"estimated","man":"manual","sqm":"SQM"}[st] }</div></div></div>'
    return out
BGC='#000' if RED else '#03060B'
CTXW="""
.red{--glass:#0A0000;--glass2:#140000;--hair:#4D0000;--hl:none}.red .card,.red .kvi,.red .seg,.red .glass{background:#0A0000!important;border-color:#4D0000!important;box-shadow:none!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important}.red .hostt{color:#FF0000!important;border-color:#7A0000!important}.red .hdot{background:#FF0000!important;border-color:#000!important}
html,body{width:1000px;height:auto!important;overflow:visible!important;background:BGC}
.blk{padding:0;margin-bottom:22px;width:1000px;position:relative}
.bt0{font-size:11.5px;font-weight:750;letter-spacing:.1em;text-transform:uppercase;color:var(--ink3);margin:0 0 8px 2px;display:flex;gap:10px;align-items:baseline}.bt0 span{font-weight:550;letter-spacing:0;text-transform:none;font-size:12px}
.ah,.ar{display:flex;align-items:center;gap:8px;padding:0 14px}
.ah{height:26px;border-top:1px solid var(--line);font-size:10.5px;font-weight:750;letter-spacing:.07em;text-transform:uppercase;color:var(--ink3)}
.ar{height:46px;border-top:1px solid var(--line)}
.c1{width:176px;display:flex;align-items:center;gap:9px;flex:none;min-width:0}.c2{width:104px;flex:none}.c3{width:96px;flex:none}.c4{width:136px;flex:none}.c5{width:96px;flex:none}.c6{flex:1;text-align:right;min-width:0}
.hh{display:flex;align-items:center;justify-content:flex-end;gap:4px;font-size:12.5px;font-weight:700;line-height:17px}.hh svg{width:11px;height:11px}
.sg{display:flex;width:11px;color:var(--ink3)}
.rcs{display:flex;gap:12px}.rc{flex:1;padding:12px 14px;border-radius:16px;display:flex;flex-direction:column;gap:12px}.row3{display:flex;align-items:center;gap:11px}.rbt{padding-top:11px;border-top:1px solid var(--line)}.bsk{display:flex;align-items:center;gap:10px}
.leg2{display:flex;gap:12px;align-items:center;padding:12px 14px;border-radius:16px}.leg2 .g{display:flex;flex-direction:column;align-items:center;gap:5px;flex:1}.leg2 .g .t3{font-size:10.5px}
.hostt{display:inline-block;font-size:9px;font-weight:800;letter-spacing:.06em;color:var(--pri);border:1px solid rgba(242,166,94,.5);border-radius:4px;padding:0 4px;line-height:13px}.red .hostt{color:#FF0000;border-color:#7A0000}
.hdot{position:absolute;right:-2px;bottom:-2px;width:11px;height:11px;border-radius:50%;background:var(--pri);border:2px solid #0B1520}
"""
def win_ctx():
    css=open('src/phase1.css').read()
    rows=a_rows(['Justin','Maya','Sam','Amy','Dev','Marco'])
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}{RCSS}{BCSS}{CTXW.replace('BGC',BGC)}</style></head><body class="{CLS}">{SVGDEF}
<div style="position:absolute;inset:0;background:#03060B url(assets/bg_app_starfield@3x.jpg) center/cover;{'display:none' if RED else ''}"></div><div style="position:relative;padding:0">
<div class="blk" id="b1"><div class="bt0">Windows · Live array<span>Bortle chip sits under the name, next to the last-frame age. Pencil = manual, gauge = SQM, no icon = estimated.</span></div>
<div class="glass" style="border-radius:18px;overflow:hidden"><div class="ah" style="border-top:0;height:30px"><div class="c1">Rig</div><div class="c2">Status</div><div class="c3">Filter · exp</div><div class="c4">Upload</div><div class="c5">Frames</div><div class="c6">Hours ↑ / ✓</div></div>{rows}</div></div>
<div class="blk" id="b2"><div class="bt0">Windows · Telescopes / Array rig cards<span>Chip + source line on every rig card.</span></div><div class="rcs">{rig_card('Justin')}{rig_card('Sam')}{rig_card('Jenna')}</div></div>
<div class="blk" id="b3" style="margin-bottom:0"><div class="bt0">Bortle chip scale<span>dark sky (blue) to bright sky (white) · night mode uses brightness only</span></div><div class="glass leg2">'''+''.join(f'<div class="g">{bchip(b,"md")}<div class="t3">{SHORT[b]}</div></div>' for b in range(1,10))+f'''</div><div class="glass leg2" style="margin-top:8px;justify-content:flex-start;gap:26px"><div class="t3" style="width:70px">Sizes</div><div style="display:flex;align-items:center;gap:8px">{bchip(4,"sm")}<span class="t3">sm · rows</span></div><div style="display:flex;align-items:center;gap:8px">{bchip(4)}<span class="t3">default</span></div><div style="display:flex;align-items:center;gap:8px">{bchip(4,"md")}<span class="t3">md · cards, headers</span></div><div style="display:flex;align-items:center;gap:8px">{bchip(4,"lg")}<span class="t3">lg · profile card</span></div></div></div>
</div></body></html>'''
CTXP="""
.red{--glass:#0A0000;--glass2:#140000;--hair:#4D0000;--hl:none}.red .card,.red .kvi,.red .seg,.red .glass{background:#0A0000!important;border-color:#4D0000!important;box-shadow:none!important;backdrop-filter:none!important;-webkit-backdrop-filter:none!important}.red .hostt{color:#FF0000!important;border-color:#7A0000!important}.red .hdot{background:#FF0000!important;border-color:#000!important}
.red .card{background:#0A0000!important;backdrop-filter:none}
html,body{height:auto!important;overflow:visible!important;width:390px;background:BGC}
.cw{width:390px;padding:0;font-family:Inter,system-ui,sans-serif;color:var(--ink);font-feature-settings:'tnum' 1,'cv11' 1;-webkit-font-smoothing:antialiased}
.blk{margin-bottom:22px}
.bt0{font-size:11.5px;font-weight:750;letter-spacing:.1em;text-transform:uppercase;color:var(--ink3);margin:0 0 8px 2px}
.mrow{display:flex;align-items:center;gap:12px;padding:10px 0;border-top:1px solid var(--line)}.mrow:first-child{border-top:0}
.hostt{display:inline-block;font-size:9px;font-weight:800;letter-spacing:.06em;color:var(--pri);border:1px solid rgba(242,166,94,.5);border-radius:4px;padding:0 4px;line-height:13px;vertical-align:1px}.red .hostt{color:#FF0000;border-color:#7A0000}
.hdot{position:absolute;right:-2px;bottom:-2px;width:11px;height:11px;border-radius:50%;background:var(--pri);border:2px solid #0B1520}
"""
def phone_ctx():
    css=open('src/v5_phone.css').read()
    ar=''
    for nm in ['Justin','Maya','Sam']:
        r=next(x for x in RIGS if x['name']==nm); f,e=r['cur']; n,st=BR[nm]
        host=' <span class="hostt">HOST</span>' if r.get('host') else ''
        ar+=f'''<div class="row" style="padding:10px 0;border-top:1px solid var(--line);align-items:flex-start;gap:11px">{av(r,36)}<div class="grow"><div class="row" style="gap:6px"><span class="t1 ell" style="font-size:15px">{nm}{host}</span>{bchip(n,"sm")}<span class="grow"></span>{status_chip(r["status"])}</div>
<div class="row" style="gap:8px;margin-top:5px"><span class="t3" style="display:flex;align-items:center;gap:6px;font-weight:600">{fdot(f)}<b style="color:var(--ink);font-weight:700">{f}</b> · {e} s · {r["tgt"]}</span><span class="grow"></span>{upload_cell(r["up"])}</div>
<div class="t3" style="margin-top:4px;font-size:11.5px">{r["acc"]} in · {r["rej"]} rejected · last frame {ago(r["age"])}</div></div></div>'''
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}{SHARED_CSS}{RCSS}{BCSS}{CTXP.replace('BGC',BGC)}</style></head><body class="{CLS}">{SVGDEF}
<div style="position:absolute;inset:0;background:#03060B url(assets/bg_app_starfield@3x.jpg) center/cover;{'display:none' if RED else ''}"></div><div class="cw" style="position:relative">
<div class="blk" id="p1"><div class="bt0">iPhone · Party members</div><div class="card" style="padding:4px 14px">{members_phone(['Justin','Maya','Sam','Amy','Dev','Rowan'])}</div></div>
<div class="blk" id="p2" style="margin-bottom:0"><div class="bt0">iPhone · Live array row</div><div class="card" style="padding:2px 14px 4px">{ar}</div></div></div></body></html>'''
if __name__=='__main__':
    open(f'ctx_windows{SFX}.html','w').write(win_ctx()); open(f'ctx_phone{SFX}.html','w').write(phone_ctx())
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageDraw, ImageFont
    O='/workspace/starparty/design/sky_checker/'
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='/usr/bin/google-chrome')
        pg=b.new_page(viewport={'width':1000,'height':900},device_scale_factor=2); pg.goto(f'file://{HERE}/ctx_windows{SFX}.html'); pg.wait_for_timeout(500)
        pg.locator('body').screenshot(path='/tmp/ctxw.png')
        print('win h',pg.evaluate('document.body.scrollHeight')); pg.close()
        pg=b.new_page(viewport={'width':390,'height':900},device_scale_factor=2); pg.goto(f'file://{HERE}/ctx_phone{SFX}.html'); pg.wait_for_timeout(500)
        pg.locator('body').screenshot(path='/tmp/ctxp.png'); print('ph h',pg.evaluate('document.body.scrollHeight')); pg.close(); b.close()
    W=Image.open('/tmp/ctxw.png').convert('RGB'); P=Image.open('/tmp/ctxp.png').convert('RGB')
    bg=(3,6,11) if not RED else (0,0,0); ink=(238,243,248) if not RED else (255,0,0); sub=(127,147,167) if not RED else (192,0,0)
    F='/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf'
    def font(sz,w=700):
        f=ImageFont.truetype(F,sz)
        try: f.set_variation_by_axes([28 if sz>=20 else 14,w])
        except Exception: pass
        return f
    pad=50; top=110
    CW=pad+W.size[0]//2+50+P.size[0]//2+pad; CH=top+max(W.size[1],P.size[1])//2+pad
    im=Image.new('RGB',(CW*2,CH*2),bg); d=ImageDraw.Draw(im)
    d.text((pad*2,36),'Bortle chip in context'+(' · night (red) variant' if RED else ''),font=font(44,750),fill=ink)
    d.text((pad*2,92),'Fictional sample data · design mockup only, not in the app',font=font(24,500),fill=sub)
    im.paste(W,(pad*2,top*2)); im.paste(P,((pad+W.size[0]//2+50)*2,top*2))
    im=im.resize((CW,CH),Image.LANCZOS); im.save(f'{O}bortle_chips_context{SFX}.png'); print(im.size)
