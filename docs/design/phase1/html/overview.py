import sys
from PIL import Image, ImageDraw, ImageFont
O='/workspace/starparty/design/phase1/'
F='/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf'
def font(sz,w=700):
    f=ImageFont.truetype(F,sz)
    try: f.set_variation_by_axes([14 if sz<20 else 28,w])
    except Exception: pass
    return f
def build(sfx):
    W=Image.open(f'{O}live_dashboard_windows{sfx}.png').convert('RGB')
    P=Image.open(f'{O}live_dashboard_iphone{sfx}.png').convert('RGB'); P=P.resize((390,P.size[1]//3),Image.LANCZOS)
    cuts=[(0,1050),(1050,1994),(1994,P.size[1])]
    CW=40+1280+50+3*390+2*24+40; CH=1200
    bg=Image.new('RGB',(CW,CH),(3,6,11) if not sfx else (0,0,0)); d=ImageDraw.Draw(bg)
    ink=(238,243,248) if not sfx else (255,0,0); sub=(127,147,167) if not sfx else (192,0,0); pri=(242,166,94) if not sfx else (255,0,0)
    d.text((40,34),'Star Party · Phase 1 live dashboard'+(' · night (red) variant' if sfx else ''),font=font(30,750),fill=ink)
    d.text((40,76),'Orion · M42 · fictional sample data · design mockup only, not in the app',font=font(15,500),fill=sub)
    y0=120+(1050-800)//2
    d.text((40,y0-30),'A · Windows host app · 1280 × 800',font=font(14,700),fill=pri); bg.paste(W,(40,y0))
    x=40+1280+50
    d.text((x,90),'B · iPhone joiner view · 390 pt wide, full length shown in 3 strips (dock is fixed at the bottom of the screen)',font=font(14,700),fill=pri)
    for i,(a,b) in enumerate(cuts):
        bg.paste(P.crop((0,a,390,b)),(x+i*414,120))
        d.rectangle((x+i*414-1,119,x+i*414+390,120+(b-a)),outline=(30,48,67) if not sfx else (77,0,0))
    bg.save(f'{O}00_overview{sfx}.png')
build(''); build('_red')
