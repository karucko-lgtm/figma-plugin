"""Visual and interaction checks against isolated sample data and the actual bundled panel."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

root=Path(__file__).parent/('preview-build' if '--preview' in sys.argv else 'plugin')
out=Path(__file__).parent/'preview-build'
out.mkdir(exist_ok=True)
html=(root/'ui.html').read_text(encoding='utf8')
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True)
    p=browser.new_page(viewport={'width':332,'height':620},device_scale_factor=1.5)
    p.set_default_timeout(4000)
    p.route('**/*',lambda route:route.abort())
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.set_content(html.split('<script>')[0])
    p.evaluate("""()=>{
      const name='Demo_road_segmentation',uid='example'
      const items=Array.from({length:1918},(_,i)=>({id:String(1000000+i),label:'demo-sample-'+(1366+i),split:'train',status:i<65?'已修改':'待审',issues:[]}))
      const current=items[71]
      const layers=Array.from({length:7},(_,i)=>({name:(i%3?'纵向':'横向')+' #'+i,node:'n'+i,cat:i%3?1:2,reason:i===1?'sam:fragmented':''}))
      const doc={dataset:uid,label:current.label,id:current.id,rev:'rev',frame:'one',layers,w:3840,h:2160,opacity:55,shown:true}
      items[11].label='TRAIN/road__name_'.repeat(12)
      window.moreLayers=()=>{
        for(let i=7;i<100;i++)layers.push({name:'纵向实例'.repeat(20)+i,node:'n'+i,cat:1,reason:'sam:too_small'})
      }
      window.fetch=async(url,{body})=>{
        const recent=[{name,uid,path:'example/road/'+name}]
        if(url.endsWith('/datasets'))return Response.json(recent)
        if(url.endsWith('/index'))return Response.json({uid,recent,items,kind:'SAM · 双掩码与实例',path:recent[0].path,paired:false,classes:[{name:'纵向',value:1},{name:'横向',value:2}]})
        if(url.includes('/native/')&&body)return Response.json({count:7,changed:3,deleted:1,plus:458,minus:32,flip:0,proof:'x'})
        throw Error('unexpected URL')
      }
      window.addEventListener('message',e=>{
        const m=e.data.pluginMessage
        if(!m?.op)return
        e.stopImmediatePropagation()
        if(m.op==='focus')window.focused=m.node
        postMessage({pluginMessage:{session:m.session,seq:m.seq,result:m.op==='info'||m.op==='prepare'?doc:true}},'*')
      },true)
    }""")
    p.add_script_tag(content=html.split('<script>')[1].split('</script>')[0])
    p.wait_for_function("()=>!document.querySelector('#pick').disabled && document.querySelectorAll('.layer').length===7")
    def check(name,w,h,dark=False):
        p.set_viewport_size({'width':w,'height':h})
        p.evaluate("(dark)=>document.documentElement.classList.toggle('figma-dark',dark)",dark)
        p.wait_for_timeout(80)
        size=p.evaluate("""()=>{
          const scroll=document.querySelector('#scroll'),list=document.querySelector('#instances')
          return [scroll.scrollHeight-scroll.clientHeight,scroll.scrollWidth-scroll.clientWidth,list.clientHeight,
          document.querySelector('footer').getBoundingClientRect().bottom,
          [...document.querySelectorAll('button:not([hidden])')].filter(b=>b.offsetWidth&&b.scrollWidth>b.clientWidth+1).map(b=>b.id)]
        }""")
        print(name,size)
        p.screenshot(path=str(out/(name+'.png')))
        assert size[1]==0 and size[3]<=h+.5 and not size[4]
        if h>=620 and name in ['light','dark']:assert size[0]<=1
    check('light',332,620)
    check('dark',332,620,True)
    p.locator('.layer').nth(3).click()
    p.wait_for_function("()=>window.focused==='n3'")
    p.click('#toggle')
    assert p.locator('#toggle').get_attribute('aria-label')=='显示标注'
    p.click('#toggle')
    p.click('#more')
    check('menu',332,620)
    p.click('#guide')
    p.click('#closeHelp')
    p.click('#filters')
    p.fill('#search','no-match')
    assert p.is_disabled('#files')
    p.click('#unfilter')
    p.select_option('#files',index=11)
    assert p.is_visible('#load')
    check('compact',290,380)
    p.click('#filters')
    p.select_option('#files',index=71)
    p.click('#preview')
    p.locator('#approval').wait_for()
    check('confirm',290,380,True)
    p.click('#abort')
    p.evaluate('moreLayers()')
    p.click('#refresh')
    p.wait_for_function("()=>document.querySelectorAll('.layer').length===100")
    p.set_viewport_size({'width':332,'height':620})
    assert p.evaluate("()=>{const list=document.querySelector('#instances');return list.scrollHeight>list.clientHeight && list.scrollWidth===list.clientWidth}")
    p.focus('#instances')
    p.keyboard.press('ArrowDown')
    p.wait_for_function("()=>window.focused==='n4'")
    assert not errors,errors
    print('PASS panel sizes, menu, focus, filters, visibility and preflight')
    browser.close()
