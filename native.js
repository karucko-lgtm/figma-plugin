// Figma sandbox. All annotation geometry lives on the user's current page.
figma.showUI(__html__,{width:332,height:620,themeColors:true,title:'MaskRefine'})
const KEY='cr-native-1', data=(node,key)=>node.getPluginData(KEY+key)
const tag=(node,key,val)=>node.setPluginData(KEY+key,String(val))
const assert=(ok,message)=>{if(!ok)throw new Error(message)}
const colors=[null,{r:.05,g:.98,b:.44},{r:.04,g:.62,b:1}]
const names=['','纵向','横向']
function paint(c){
  const channel=i=>.55+.44*Math.cos(c*2.39996+i*2.0944)
  return [{type:'SOLID',color:colors[c]||{r:channel(0),g:channel(1),b:channel(2)}}]
}
const allowed=['VECTOR','BOOLEAN_OPERATION','RECTANGLE','ELLIPSE','POLYGON','STAR','LINE','GROUP']
const integer=n=>Math.abs(n-Math.round(n))<.001
const identity=t=>t[0][0]===1&&t[1][1]===1&&t[0][1]===0&&t[1][0]===0
let pending=null
function root(){
  const found=figma.currentPage.children.filter(n=>data(n,'doc'))
  assert(found.length<=1,'此页有多个标注画框，请将其分到不同页面。')
  return found[0]
}
function parse(r){
  const d=JSON.parse(data(r,'doc'))
  if(!d.dataset)d.dataset='legacy'
  return d
}
function structure(r){
  assert(r&&r.type==='FRAME','请先导入图片')
  const d=parse(r)
  const bg=r.children.find(n=>n.id===d.bg)
  const cats=d.cats.map(id=>r.children.find(n=>n.id===id))
  assert(bg&&cats.every(Boolean),'请撤销对底图或类别画框的删除')
  function valid(n){return n.width===d.w&&n.height===d.h&&identity(n.relativeTransform)&&n.x===0&&n.y===0}
  assert(r.width===d.w&&r.height===d.h&&identity(r.relativeTransform)&&r.layoutMode==='NONE','标注画框只能平移。请还原缩放、旋转或自动布局。')
  assert(valid(bg)&&bg.locked&&bg.fills.length===1&&bg.fills[0].imageHash===d.image,'请还原并锁定原图，原图不能移动或替换')
  assert(cats.every(n=>valid(n)&&n.layoutMode==='NONE'&&!n.fills.length&&!n.strokes.length),'类别画框的位置、尺寸或样式已改变，请还原')
  return {d,cats,bg}
}
// Compare geometry rather than viewport, names, selection or review visibility.
function content(n){
  const fields=['type','relativeTransform','width','height','opacity','strokes','strokeWeight',
    'strokeAlign','strokeCap','strokeJoin','dashPattern','cornerRadius','topLeftRadius','topRightRadius',
    'bottomLeftRadius','bottomRightRadius','arcData','booleanOperation','pointCount','innerRadius','effects',
    'isMask','strokeTopWeight','strokeBottomWeight','strokeLeftWeight','strokeRightWeight']
  const g=fields.map(k=>n[k])
  if('fills' in n)g.push(n.fills)
  if(n.type==='VECTOR')g.push(n.vectorPaths)
  if('children' in n)g.push(n.children.map(c=>[c.visible,content(c)]))
  return g
}
function signature(n){
  const text=JSON.stringify(content(n))
  let a=0x811c9dc5,b=5381
  for(let i=0;i<text.length;i++){
    a=Math.imul(a^text.charCodeAt(i),16777619)
    b=Math.imul(b,33)^text.charCodeAt(i)
  }
  return text.length+'-'+(a>>>0)+'-'+(b>>>0)
}
function scan(r){
  const {d,cats,bg}=structure(r)
  assert(r.children.length===1+cats.length,'存在未归类的图形。请选中图形后指定类别。')
  const rows=[]
  for(let c=1;c<=cats.length;c++)for(const node of cats[c-1].children){
    assert(allowed.includes(node.type),'类别中仅支持矢量、形状、组和布尔结果')
    const prev=d.orig[node.id]
    const stamp=signature(node)
    rows.push({node,cat:c,id:prev?prev.id:null,stamp,edited:!prev||prev.stamp!==stamp})
  }
  const dirty=rows.length!==Object.keys(d.orig).length||rows.some(a=>a.edited||a.cat!==d.orig[a.node.id].cat)
  return {d,cats,bg,rows,dirty}
}
function summary(r){
  if(!r)return null
  const {d,cats}=structure(r)
  const layers=[]
  for(let j=0;j<cats.length;j++)for(const n of cats[j].children){
    const prev=d.orig[n.id]
    layers.push({node:n.id,name:n.name,cat:j+1,reason:prev?prev.reason:''})
  }
  return {dataset:d.dataset,frame:r.id,label:d.label||d.id,id:d.id,rev:d.rev,w:d.w,h:d.h,layers,opacity:Math.round(cats[0].opacity*100),shown:cats[0].visible}
}
function mount(parent,n,x,y,w,h){
  parent.appendChild(n)
  n.x=x;n.y=y;n.resize(w,h)
  n.fills=[];n.strokes=[]
  if(n.type==='FRAME')n.clipsContent=true
  return n
}
function cleanOrFail(old){
  if(old)assert(!scan(old).dirty,'当前画框有未保存的增删或修改。请先预检保存，或在 Figma 中撤销。')
}
function draw(v,bytes,old,test=false){
  cleanOrFail(old)
  const image=figma.createImage(bytes)
  const centre=figma.viewport.center
  const r=figma.createFrame()
  try{
    r.resize(v.w,v.h)
    r.name='CrackRefine / '+(v.label||v.id)
    r.x=old?old.x:Math.round(centre.x-v.w/2);r.y=old?old.y:Math.round(centre.y-v.h/2)
    r.fills=[];r.clipsContent=true
    const bg=mount(r,figma.createRectangle(),0,0,v.w,v.h)
    bg.name='原图 · 锁定'
    bg.fills=[{type:'IMAGE',imageHash:image.hash,scaleMode:'FILL'}]
    bg.locked=true
    const classes=v.classes||[1,2].map(value=>({value,name:names[value]}))
    const cats=classes.map(cls=>{
      const frame=mount(r,figma.createFrame(),0,0,v.w,v.h)
      frame.name=cls.value+' / '+cls.name
      frame.opacity=.55
      return frame
    })
    const orig={}
    for(const layer of v.layers){
      const n=figma.createVector()
      cats[layer.cat-1].appendChild(n)
      n.name=(layer.reason?'⚑ ':'')+classes[layer.cat-1].name+' #'+layer.id
      n.vectorPaths=[{windingRule:'EVENODD',data:layer.path}]
      n.fills=paint(layer.cat);n.strokes=[]
      n.x=layer.box[0];n.y=layer.box[1]
      orig[n.id]={id:layer.id,stamp:signature(n),cat:layer.cat,reason:layer.reason}
    }
    tag(r,'doc',JSON.stringify({dataset:v.dataset||'legacy',label:v.label,id:v.id,w:v.w,h:v.h,rev:v.rev,imageDigest:v.imageDigest,bg:bg.id,
                                image:image.hash,cats:cats.map(f=>f.id),orig}))
    const info=summary(r)
    if(test)return r
    figma.currentPage.selection=[]
    figma.viewport.scrollAndZoomIntoView([r])
    if(old)old.remove()
    figma.commitUndo()
    return info
  }catch(e){r.remove();throw e}
}
function assign(r,c,test=false){
  const {cats}=structure(r)
  const dest=cats[c-1],sel=figma.currentPage.selection.slice()
  assert(sel.length&&dest,'请先选中钢笔路径、形状或布尔运算结果')
  const b=dest.absoluteTransform
  const plans=sel.map(n=>{
    assert(allowed.includes(n.type)&&!n.locked,'仅可归类未锁定的矢量、形状、组和布尔结果')
    assert(n.parent===figma.currentPage||n.parent===r||cats.includes(n.parent),'请选中类别内的顶层图形，或将新路径移到当前画框下')
    const t=n.absoluteTransform
    const bounds=n.absoluteRenderBounds||n.absoluteBoundingBox
    assert(bounds&&bounds.x+Math.max(bounds.width,1)>b[0][2]&&bounds.y+Math.max(bounds.height,1)>b[1][2]&&bounds.x<b[0][2]+r.width&&bounds.y<b[1][2]+r.height,'图形必须与原图相交')
    return {n,t:[[t[0][0],t[0][1],t[0][2]-b[0][2]],[t[1][0],t[1][1],t[1][2]-b[1][2]]]}
  })
  for(const {n,t} of plans){
    if(n.parent!==dest){dest.appendChild(n);n.relativeTransform=t}
    if(n.type!=='GROUP'){
      if(Array.isArray(n.fills)&&n.fills.length)n.fills=paint(c)
      if(n.strokes.length)n.strokes=paint(c)
    }
  }
  dest.visible=true
  figma.currentPage.selection=sel
  if(!test)figma.commitUndo()
  return summary(r)
}
function validateShape(n){
  assert(allowed.includes(n.type)&&!n.isMask&&!n.effects.some(e=>e.visible!==false),'请先移除图层效果、蒙版或不支持的子图层')
  if('children' in n)n.children.forEach(validateShape)
}
async function rasterize(node,d){
  validateShape(node)
  // Use a transparent, pixel-aligned crop. The parent class opacity is display-only.
  const temp=figma.createFrame()
  try{
    temp.fills=[];temp.clipsContent=true;temp.x=0;temp.y=0
    const t=node.relativeTransform
    const copy=node.clone()
    temp.appendChild(copy)
    copy.visible=true;copy.opacity=1;copy.relativeTransform=t
    const a=copy.absoluteRenderBounds
    assert(a,'图层无可见内容，请检查填充或描边')
    const x=Math.max(0,Math.floor(a.x)-1),y=Math.max(0,Math.floor(a.y)-1)
    const w=Math.min(d.w,Math.ceil(a.x+a.width)+1)-x,h=Math.min(d.h,Math.ceil(a.y+a.height)+1)-y
    assert(w>0&&h>0,'图层已完全移出原图，请移回或删除')
    temp.resize(w,h)
    copy.relativeTransform=[[t[0][0],t[0][1],t[0][2]-x],[t[1][0],t[1][1],t[1][2]-y]]
    const bytes=await temp.exportAsync({format:'PNG',constraint:{type:'SCALE',value:1},contentsOnly:true,useAbsoluteBounds:true})
    return {x,y,png:figma.base64Encode(bytes)}
  }finally{temp.remove()}
}
function stampOf(s){
  return JSON.stringify([s.d.rev,s.rows.map(a=>[a.node.id,a.cat,a.stamp])])
}
async function prepare(r){
  const s=scan(r),stamp=stampOf(s)
  const layers=[]
  for(const row of s.rows){
    const shape={cat:row.cat,id:row.id}
    if(row.edited)Object.assign(shape,await rasterize(row.node,s.d))
    layers.push(shape)
  }
  assert(stampOf(scan(r))===stamp,'导出期间画布有变化，请再次预检')
  pending={rootId:r.id,stamp}
  return {dataset:s.d.dataset,id:s.d.id,rev:s.d.rev,imageDigest:s.d.imageDigest,layers}
}
// No dataset is loaded by this test. Always dispose of the tiny test frame.
async function selfTest(){
  const page=figma.currentPage
  const previous=page.selection.slice()
  const prior=pending
  let scratch
  try{
    scratch=draw({id:'自检',w:24,h:16,rev:'test',imageDigest:'test',layers:[
      {id:3,cat:1,box:[2,3,8,6],path:'M 0 0 L 8 0 L 8 6 L 0 6 Z M 2 2 L 2 4 L 4 4 L 4 2 Z'},
      {id:4,cat:2,box:[11,8,1,1],path:'M 0 0 L 1 0 L 1 1 L 0 1 Z'}
    ]},figma.base64Decode('iVBORw0KGgoAAAANSUhEUgAAABgAAAAQCAAAAAApT+BJAAAADklEQVR4XmNgGAWDCQAAAZAAAa4AEQkAAAAASUVORK5CYII='),null,true)
    const state=scan(scratch)
    assert(!state.dirty,'导入后的图层状态异常')
    const n=state.rows[0].node
    const alpha=await rasterize(n,state.d)
    const tiny=await rasterize(state.rows[1].node,state.d)
    n.x+=1
    const a=mount(scratch,figma.createRectangle(),12,2,5,5)
    const b=mount(scratch,figma.createRectangle(),15,2,5,5)
    a.fills=paint(1);b.fills=paint(1)
    const union=figma.union([a,b],scratch)
    page.selection=[union]
    assign(scratch,2,true)
    const result=await prepare(scratch)
    const added=result.layers.find(item=>item.id===null)
    assert(added&&added.cat===2&&result.layers[0].x===2&&!result.layers[1].png,'移动或实例归类校验失败')
    return [alpha,tiny,added]
  }finally{
    pending=prior
    if(scratch&&!scratch.removed)scratch.remove()
    if(page===figma.currentPage)page.selection=previous.filter(n=>!n.removed)
  }
}
function validate(r){
  const s=scan(r)
  assert(pending&&pending.rootId===r.id&&stampOf(s)===pending.stamp,'画布已变化，请重新预检')
  return s
}
function saved(r,m){
  const s=validate(r)
  const orig={}
  s.rows.forEach((row,i)=>{
    const prev=s.d.orig[row.node.id]
    orig[row.node.id]={id:m.ids[i],cat:row.cat,stamp:row.stamp,reason:prev?prev.reason:''}
  })
  s.d.orig=orig;s.d.rev=m.rev
  tag(r,'doc',JSON.stringify(s.d));pending=null
  figma.commitUndo()
  return summary(r)
}
async function dispatch(m){
  if(m.op==='selfTest')return selfTest()
  const r=root()
  if(m.op!=='info'&&r&&m.dataset)assert(parse(r).dataset===m.dataset,'画框属于其他数据集，请点「重连」')
  if(m.op==='switch'){
    assert((r?r.id:null)===m.frame,'画框已变化，请重连后再切换')
    cleanOrFail(r)
    pending=null
    if(r){r.remove();figma.commitUndo()}
    return null
  }
  if(m.op==='draw'){
    assert(m.v.dataset===m.dataset,'图像来源与当前数据集不一致')
    if(m.from)assert(r&&r.id===m.from,'当前画框已变化，切图已取消。')
    return draw(m.v,m.bytes,r)
  }
  if(m.op==='turn'){
    assert(r&&r.id===m.frame&&parse(r).id===m.id,'当前画框已变化，请刷新。')
    return scan(r).dirty
  }
  if(m.op==='info')return summary(r)
  if(m.op==='clean'){cleanOrFail(r);return true}
  if(m.op==='close'){cleanOrFail(r);if(r)r.remove();figma.commitUndo();return null}
  if(m.op==='assign')return assign(r,m.cat)
  if(m.op==='prepare')return prepare(r)
  if(m.op==='validate'){validate(r);return true}
  if(m.op==='saved')return saved(r,m)
  const {cats}=structure(r)
  if(m.op==='view'){
    for(const f of cats){f.opacity=m.opacity/100;f.visible=m.shown}
  }else if(m.op==='focus'){
    const node=m.node?cats.reduce((list,c)=>list.concat(c.children),[]).find(a=>a.id===m.node):r
    assert(node,'图层已更改，请刷新实例列表')
    figma.currentPage.selection=node===r?[]:[node]
    figma.viewport.scrollAndZoomIntoView([node])
  }else throw Error('未知请求')
  return true
}
let queue=Promise.resolve()
figma.ui.onmessage=m=>{
  if(m.op==='resize'){
    if(Number.isFinite(m.w)&&Number.isFinite(m.h))figma.ui.resize(Math.max(290,Math.round(m.w)),Math.max(380,Math.round(m.h)))
    return
  }
  queue=queue.catch(()=>{}).then(()=>dispatch(m)).then(result=>figma.ui.postMessage({seq:m.seq,session:m.session,result}),
    error=>figma.ui.postMessage({seq:m.seq,session:m.session,error:String(error.message||error)}))
}
