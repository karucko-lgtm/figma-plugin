"""Exercise the compiled plugin against an in-memory Figma page and local fake queue."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

root=Path(__file__).parent/('preview-build' if '--preview' in sys.argv else 'plugin')
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome",headless=True)
    page=browser.new_page(viewport={"width":332,"height":620})
    page.set_default_timeout(4000)
    page.route('**/*',lambda route:route.abort())
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.set_content((root/'ui.html').read_text(encoding='utf8').split('<script>')[0])
    page.evaluate("""()=>{
      const handlers={},page={id:'page',selection:[],children:[]}
      let index=0
      function create(type){
        const data={}
        const node={type,id:String(++index),layoutMode:'NONE',visible:true,removed:false,
          relativeTransform:[[1,0,0],[0,1,0]],children:[],fills:[],strokes:[],
          getPluginData:k=>data[k]||'',setPluginData:(k,v)=>data[k]=v,
          resize(w,h){this.width=w;this.height=h},
          appendChild(n){n.parent.children=n.parent.children.filter(x=>x!==n);n.parent=this;this.children.push(n)},
          remove(){this.parent.children=this.parent.children.filter(x=>x!==this);this.removed=true},
          parent:page}
        page.children.push(node)
        return node
      }
      window.__html__=''
      window.figma={showUI(){},commitUndo(){},currentPage:page,
        viewport:{center:{x:0,y:0},scrollAndZoomIntoView(nodes){window.fitted=nodes.length}},
        on:(k,fn)=>handlers[k]=fn,ui:{postMessage:m=>postMessage({pluginMessage:m},'*')},
        createImage:bytes=>({hash:String(bytes.length)}),createFrame:()=>create('FRAME'),
        createVector:()=>create('VECTOR'),createRectangle:()=>create('RECTANGLE')}
      window.controls=()=>page.children.filter(n=>n.type==='RECTANGLE')
      window.frame=()=>page.children.find(n=>n.type==='FRAME')
      window.commits=0
      window.fetch=async(url,{body})=>{
        const key=url.split('/').pop()
        const recent=['legacy','new'].map(uid=>({uid,name:uid,path:uid}))
        const uid=key==='pick'?'new':url.split('/datasets/')[1]?.split('/')[0]
        const classes=(uid==='legacy'?[1,2]:[3,7,21]).map(value=>({name:'class'+value,value}))
        if(key==='datasets')return Response.json(recent)
        if(key==='active'||url.includes('/visited/'))return Response.json(true)
        if(key==='index'||key==='pick')return Response.json({recent,uid,classes,path:uid,paired:uid==='new',items:['a','b','c'].map(id=>({id,status:'待审',issues:id==='b'?[]:[1]}))})
        if(url.includes('/image/'))return new Response(new Uint8Array([1]))
        if(!url.includes('/native/'))throw Error('unexpected request')
        if(!body)return Response.json({dataset:uid,classes,id:key,w:3840,h:2160,rev:'1',layers:[{id:1,cat:1,box:[0,0],path:'M 0 0 Z'}]})
        if(JSON.parse(body).commit)window.commits++
        return Response.json({rev:'2',ids:[],changed:0,deleted:1,plus:0,minus:1,flip:0,count:0,proof:'x'})
      }
      window.addEventListener('message',e=>{if(e.data.pluginMessage?.op){
        e.stopImmediatePropagation()
        figma.ui.onmessage(e.data.pluginMessage)
      }},true)
    }""")
    page.add_script_tag(content=(root/'code.js').read_text(encoding='utf8'))
    page.add_script_tag(content=(root/'ui.html').read_text(encoding='utf8').split('<script>')[1].split('</script>')[0])
    def wait(expr):
        try:page.wait_for_function("()=>!document.querySelector('#load').disabled && ("+expr+")")
        except Exception:
            print(errors,page.inner_text('#note'))
            raise
    wait("document.querySelector('#account').textContent==='本地已连接'")
    page.click('#filters')
    page.select_option('#filter',label='SAM 复核')
    page.click('#filters')
    page.click('#load')
    page.click('#load')
    wait("frame()?.name==='CrackRefine / a' && controls().length===0 && fitted===1")
    assert page.is_disabled('#prev') and not page.locator('#nav').count()
    page.click('#next')
    wait("frame().name==='CrackRefine / c'")
    assert page.is_disabled('#next')
    page.evaluate('frame().children[1].children[0].remove()')
    page.click('#prev')
    wait("!document.querySelector('#approval').hidden")
    assert page.inner_text('#advance')=='同步并上一张'
    assert page.evaluate("commits===0 && frame().name==='CrackRefine / c'")
    page.click('#abort')
    page.click('#pick')
    wait("document.querySelector('#note').textContent.includes('未保存')")
    assert page.input_value('#recent')=='legacy'
    page.click('#prev')
    page.check('#empty')
    page.click('#advance')
    wait("commits===1 && frame().name==='CrackRefine / a'")
    page.click('#pick')
    wait("!frame() && document.querySelector('#recent').value==='new'")
    page.click('#load')
    assert not page.evaluate("!!frame()")
    page.click('#load')
    wait('frame()?.children.length===4')
    page.select_option('#recent','legacy')
    wait("!frame() && document.querySelector('#recent').value==='legacy'")
    page.click('#load')
    page.click('#load')
    wait('frame()?.children.length===3')
    assert page.evaluate('controls().length===0 && frame().children.length===3')
    assert not errors,errors
    print('PASS: no canvas buttons, filtered panel navigation, boundary, dirty preview, cancel, reverse save, cleanup')
    browser.close()
