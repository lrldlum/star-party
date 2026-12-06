import sys
from playwright.sync_api import sync_playwright
sfx=sys.argv[1] if len(sys.argv)>1 else ''
O='/workspace/starparty/design/phase1/'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome')
    for sc,tag in [(1,''),(2,'@2x')]:
        pg=b.new_page(viewport={'width':1280,'height':800},device_scale_factor=sc)
        pg.goto(f'file://{O}html/windows{sfx}.html'); pg.wait_for_timeout(400)
        pg.screenshot(path=f'{O}live_dashboard_windows{sfx}{tag}.png')
        if sc==1:
            print('win overflow',pg.evaluate("""()=>{const m=document.querySelector('.main');const r=[...m.querySelectorAll('*')].filter(e=>!e.closest('svg')&&(e.getBoundingClientRect().bottom>800||e.scrollWidth>e.clientWidth+1&&getComputedStyle(e).overflow!='visible')).map(e=>e.className+':'+e.textContent.slice(0,18)).slice(0,6);return [r,document.querySelector('.acard').getBoundingClientRect().bottom,document.querySelector('.fcard').getBoundingClientRect().bottom]}"""))
        pg.close()
    pg=b.new_page(viewport={'width':390,'height':844},device_scale_factor=3)
    pg.goto(f'file://{O}html/iphone{sfx}.html'); pg.wait_for_timeout(400)
    print('phone h',pg.evaluate("document.querySelector('.ph').getBoundingClientRect().height"))
    pg.screenshot(path=f'{O}live_dashboard_iphone{sfx}.png',full_page=True)
    print(pg.evaluate("""()=>[...document.querySelectorAll('.ph *')].filter(e=>!e.closest('svg')&&e.getBoundingClientRect().right>391).map(e=>e.className+':'+e.textContent.slice(0,20)).slice(0,5)"""))
    b.close()
