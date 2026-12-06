import sys
from playwright.sync_api import sync_playwright
sfx=sys.argv[1] if len(sys.argv)>1 else ''
H='/workspace/starparty/design/sky_checker/html/'; O='/workspace/starparty/design/sky_checker/'
JS="""()=>{const m=document.querySelector('.main');const bad=[...m.querySelectorAll('*')].filter(e=>!e.closest('svg')&&e.children.length==0&&e.scrollWidth>e.clientWidth+1&&getComputedStyle(e).overflow!='visible').map(e=>e.className+':'+e.textContent.slice(0,14));
const win=document.querySelector('.win').getBoundingClientRect();const over=[...m.querySelectorAll('.glass,.kvi')].filter(e=>e.getBoundingClientRect().bottom>800||e.getBoundingClientRect().right>1281).map(e=>e.className);return {bad:bad.slice(0,8),over,gb:document.querySelector('.gcard')&&document.querySelector('.gcard').getBoundingClientRect().bottom,sh:document.querySelector('.gcard')&&document.querySelector('.gcard').scrollHeight,ch:document.querySelector('.gcard')&&document.querySelector('.gcard').clientHeight}}"""
JSP="""()=>[...document.querySelectorAll('.ph *')].filter(e=>!e.closest('svg')&&e.getBoundingClientRect().right>390.5).map(e=>e.className+':'+e.textContent.slice(0,14)).slice(0,6)"""
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome')
    for name,out in [('sky_windows','sky_checker_windows'),('sky_moonup','sky_checker_moonup_state'),('bortle_windows','bortle_profile_windows')]:
        import os
        if not os.path.exists(f'{H}{name}{sfx}.html'): continue
        for sc,tag in [(1,''),(2,'@2x')]:
            pg=b.new_page(viewport={'width':1280,'height':800},device_scale_factor=sc)
            pg.goto(f'file://{H}{name}{sfx}.html'); pg.wait_for_timeout(500)
            if name=='sky_moonup' and sc==2: pg.close(); continue
            pg.screenshot(path=f'{O}{out}{sfx}{tag}.png' if name!='bortle_windows' or sc==1 else f'{O}{out}{sfx}{tag}.png')
            if sc==1: print(name,pg.evaluate(JS))
            pg.close()
    for name,out in [('sky_iphone','sky_checker_iphone'),('bortle_iphone','bortle_profile_iphone')]:
        if not os.path.exists(f'{H}{name}{sfx}.html'): continue
        pg=b.new_page(viewport={'width':390,'height':844},device_scale_factor=3)
        pg.goto(f'file://{H}{name}{sfx}.html'); pg.wait_for_timeout(500)
        print(name,'h',pg.evaluate("document.querySelector('.ph').getBoundingClientRect().height"),pg.evaluate(JSP))
        pg.screenshot(path=f'{O}{out}{sfx}.png',full_page=True); pg.close()
    b.close()
