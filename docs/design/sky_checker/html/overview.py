import sys
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright
O='/workspace/starparty/design/sky_checker/'; H=O+'html/'
F='/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf'
def font(sz,w=700):
    f=ImageFont.truetype(F,sz)
    try: f.set_variation_by_axes([14 if sz<20 else 28,w])
    except Exception: pass
    return f
def cuts(page,total):
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path='/usr/bin/google-chrome'); pg=b.new_page(viewport={'width':390,'height':844}); pg.goto('file://'+H+page); pg.wait_for_timeout(300)
        tops=pg.evaluate("""(()=>{const out=[];for(const e of document.querySelector('.body').children){const T=x=>Math.round(x.getBoundingClientRect().top+scrollY);if(e.style.flexDirection=='column'){[...e.children].forEach(c=>out.push(T(c)));continue}
 const p=e.previousElementSibling; if(p&&p.querySelector&&p.querySelector('.lbl')&&p.style.flexDirection!='column')continue; out.push(T(e))}return out})()"""); b.close()
    out=[0]
    for k in (1,2):
        tgt=total*k/3; out.append(min(tops,key=lambda t:abs(t-tgt))-8)
    return out+[total]
def build(sfx):
    red=bool(sfx)
    bgc=(0,0,0) if red else (3,6,11); ink=(255,0,0) if red else (238,243,248); sub=(192,0,0) if red else (127,147,167); pri=(255,0,0) if red else (242,166,94); ln=(77,0,0) if red else (30,48,67)
    SW=Image.open(f'{O}sky_checker_windows{sfx}.png').convert('RGB'); SP=Image.open(f'{O}sky_checker_iphone{sfx}.png').convert('RGB'); SP=SP.resize((390,SP.size[1]//3),Image.LANCZOS)
    BW=Image.open(f'{O}bortle_profile_windows{sfx}.png').convert('RGB'); BP=Image.open(f'{O}bortle_profile_iphone{sfx}.png').convert('RGB'); BP=BP.resize((390,BP.size[1]//3),Image.LANCZOS)
    CX=Image.open(f'{O}bortle_chips_context{sfx}.png').convert('RGB'); CX=CX.crop((0,100,CX.size[0],CX.size[1])); MU=Image.open(f'{O}sky_checker_moonup_state{sfx}.png').convert('RGB').crop((240,100,1270,790))
    cs=cuts(f'sky_iphone{sfx}.html',SP.size[1]); cb=cuts(f'bortle_iphone{sfx}.html',BP.size[1])
    sh=max(c2-c1 for c1,c2 in zip(cs,cs[1:])); bh=max(c2-c1 for c1,c2 in zip(cb,cb[1:]))
    CW=40+1280+50+3*414+30; 
    y_title=34; yA=130; hA=max(800+60,sh+40); yB=yA+hA+70; hB=max(800+60,bh+40); yC=yB+hB+70; hC=max(CX.size[1],MU.size[1])+40
    CH=yC+hC+40
    bg=Image.new('RGB',(CW,CH),bgc); d=ImageDraw.Draw(bg)
    d.text((40,y_title),'Star Party · Sky Checker + Bortle profile'+(' · night (red) variant' if red else ''),font=font(30,750),fill=ink)
    d.text((40,76),'Orion party · Dark Site, ME · fictional sample data · design mockup only, not in the app',font=font(15,500),fill=sub)
    def strips(P,c,x,y,label):
        d.text((x,y-30),label,font=font(14,700),fill=pri)
        for i,(a,b) in enumerate(zip(c,c[1:])):
            bg.paste(P.crop((0,a,390,b)),(x+i*414,y)); d.rectangle((x+i*414-1,y-1,x+i*414+390,y+(b-a)),outline=ln)
    x=40+1280+50
    d.text((40,yA-30),'A · Sky Checker · Windows host app · 1280 × 800 · Sky selected in the sidebar',font=font(14,700),fill=pri); bg.paste(SW,(40,yA))
    strips(SP,cs,x,yA,'B · Sky Checker · iPhone · 390 pt wide, shown in 3 strips')
    d.text((40,yB-30),'C · Profile · Windows host app · Bortle card in its three states',font=font(14,700),fill=pri); bg.paste(BW,(40,yB))
    strips(BP,cb,x,yB,'D · Profile · iPhone · 390 pt wide, shown in 3 strips (Save bar is fixed at the bottom)')
    d.text((40,yC-30),'E · Bortle chips in context (live array, rig cards, party members)',font=font(14,700),fill=pri); bg.paste(CX,(40,yC))
    xm=40+CX.size[0]+30
    d.text((xm,yC-30),'F · State: moon-up night (illustrative, Wed Dec 16 · 50% moon) · rating caps at Fair',font=font(14,700),fill=pri); bg.paste(MU,(xm,yC))
    bg.save(f'{O}00_overview{sfx}.png'); print(bg.size,cs,cb)
build(''); build('_red')
