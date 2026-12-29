const $=id=>document.getElementById(id)
let seq=0,items=[],rows=[],doc=null,consent=false,candidate=null,busy=false
let confirmTurn=null
let project=null,noteTimer,selectedNode=null
const calls=new Map()
const session=Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')
function send(m){parent.postMessage({pluginMessage:m},'*')}
function rpc(op,more={}){
  return new Promise((resolve,reject)=>{
    const id=++seq
    const timer=setTimeout(()=>{calls.delete(id);reject(Error('Figma 未响应 '+op+'，请重连'))},op==='info'?8000:90000)
    calls.set(id,{resolve,reject,timer})
    send({seq:id,session,op,dataset:project?.uid,...more})
  })
}
window.onmessage=e=>{
  const m=e.data?.pluginMessage
  if(!m||m.session!==session)return
  if(!calls.has(m.seq))return
  const p=calls.get(m.seq)
  clearTimeout(p.timer)
  calls.delete(m.seq)
  if(m.error)p.reject(Error(m.error));else p.resolve(m.result)
}
async function api(path,body,binary=false){
  let r
  try{
    r=await fetch(LOCAL_API+path,{method:body===undefined?'GET':'POST',
      headers:{'X-Crack-Key':LOCAL_KEY,'Content-Type':'application/json'},
      body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(path==='/datasets/pick'?720000:180000)})
  }catch{
    connection('未连接')
    throw Error('数据集暂未连接。请在右上角「更多选项」中点「重连」。')
  }
  if(!r.ok)throw Error((await r.json().catch(()=>null))?.detail||'请求失败 '+r.status)
  return binary?new Uint8Array(await r.arrayBuffer()):r.json()
}
function connection(t){
  $('account').textContent=t
  $('account').dataset.online=String(t==='本地已连接')
}
function note(t,bad=false){
  clearTimeout(noteTimer)
  $('note').textContent=t
  $('note').className=bad==='warning'?'warning':bad?'bad':''
  if(t&&!bad&&!candidate&&!t.includes('…'))noteTimer=setTimeout(()=>note(''),3500)
}
function must(v,t){if(!v)throw Error(t)}
function reset(preserveImport=false){
  if(!preserveImport)confirmTurn=null
  candidate=null
  $('regular').hidden=!doc;$('approval').hidden=true
  if(!confirmTurn)note('')
}
async function act(fn){
  if(busy)return
  busy=true
  document.querySelectorAll('button,select,input').forEach(b=>b.disabled=true)
  try{await fn()}catch(e){reset();note(e.message,true)}
  finally{
    busy=false
    document.querySelectorAll('button,select,input').forEach(b=>b.disabled=false)
    updateQueue()
  }
}
function command(id,fn){$(id).onclick=()=>act(()=>{
  closeMenu()
  if(!['commit','advance'].includes(id))reset(['load','next','prev'].includes(id))
  return fn()
})}
function updateQueue(){
  const sel=$('files'),count=rows.length
  const different=doc&&sel.value!==doc.id
  const filtered=$('search').value.trim()||$('filter').selectedIndex||$('split').value
  $('filters').classList.toggle('filtered',!!filtered)
  $('total').textContent=count?(sel.selectedIndex+1)+' / '+count:'0 张'
  sel.title=sel.selectedOptions[0]?.textContent||''
  $('legend').textContent=doc?(different?'画布 · '+doc.label:doc.w+' × '+doc.h+' px'):''
  $('legend').title=doc?.label||''
  $('load').hidden=!count||!!(doc&&!different&&!confirmTurn)
  $('load').textContent=confirmTurn?'确认导入':doc?'载入所选图像':'导入到画布'
  if(!busy){
    sel.disabled=!count
    $('prev').disabled=!doc||!step(-1)
    $('next').disabled=!doc||!step(1)
  }
}
function queue(id){
  const query=$('search').value.trim().toLowerCase(),filter=$('filter').value
  const done=items.filter(r=>['通过','已修改'].includes(r.status)).length
  $('progressText').textContent='已完成 '+done+' / '+items.length
  $('ratio').textContent=Math.round(100*done/(items.length||1))+'%'
  $('meter').style.width=(100*done/(items.length||1))+'%'
  rows=items.filter(r=>(!$('split').value||r.split===$('split').value)&&(r.label||r.id).toLowerCase().includes(query)&&
    (filter==='全部'||(filter==='SAM 复核'?r.issues.length:r.status===filter)))
  $('files').replaceChildren(...rows.map(r=>new Option((r.label||r.id)+'  ·  '+r.status,r.id)))
  if(!rows.length)$('files').add(new Option('没有匹配的图像',''))
  if(rows.some(r=>r.id===id))$('files').value=id
  updateQueue()
}
function display(d){
  if(doc?.frame!==d?.frame)selectedNode=null
  doc=d
  for(const id of ['remove','current','layers','assign'])$(id).hidden=!d
  $('regular').hidden=!d||!!candidate
  $('emptyView').hidden=!!d
  const layers=d?.layers||[]
  $('count').textContent=layers.length
  if(!layers.some(n=>n.node===selectedNode))selectedNode=layers.find(n=>n.reason)?.node||layers[0]?.node
  $('instances').replaceChildren(...layers.map((r,i)=>{
    const row=$('item').content.firstElementChild.cloneNode(true)
    row.id='instance-'+i
    row.dataset.node=r.node
    row.style.setProperty('--marker',r.cat===1?'#10bc71':r.cat===2?'#0d99ff':'hsl('+Math.round(137.5*r.cat)+' 70% 50%)')
    const reason=r.reason?.split(':').pop()
    const issue=({fragmented:'分割碎片化',low_iou:'重叠度偏低',area_out_of_range:'面积异常',too_small:'目标过小'})[reason]||reason
    const name=r.name.replace(/^⚑\s*/,'')
    row.querySelector('.label').textContent=name
    row.querySelector('.issue').textContent=issue||''
    row.title='定位 '+name+(issue?' · 待复核 · '+issue:'')
    row.onclick=()=>act(()=>{reset();return focus(i)})
    return row
  }))
  highlight()
  $('opacity').value=d?.opacity||55
  visibility()
  updateQueue()
}
function highlight(){
  const list=$('instances')
  list.removeAttribute('aria-activedescendant')
  for(const row of list.children){
    const on=row.dataset.node===selectedNode
    row.setAttribute('aria-selected',String(on))
    if(on){
      list.setAttribute('aria-activedescendant',row.id)
      const a=row.getBoundingClientRect(),b=list.getBoundingClientRect()
      if(a.top<b.top)list.scrollTop+=a.top-b.top
      if(a.bottom>b.bottom)list.scrollTop+=a.bottom-b.bottom
    }
  }
}
function recent(list,uid){
  const options=list.map(r=>{
    const opt=new Option(list.filter(i=>i.name===r.name).length>1?r.name+' · '+r.path:r.name,r.uid)
    opt.title=r.path
    return opt
  })
  $('recent').replaceChildren(new Option('最近使用的数据集…',''),...options)
  $('recent').value=uid||''
}
function activate(result){
  const changed=project?.uid!==result.uid
  project=result
  items=result.items
  if(changed){
    consent=false;confirmTurn=null;$('load').textContent='导入到画布'
    $('filter').selectedIndex=0;$('split').selectedIndex=0;$('search').value=''
  }
  recent(result.recent,result.uid)
  connection('本地已连接')
  $('recent').title=result.path
  $('emptyTitle').textContent='尚未载入图像'
  $('emptyHint').textContent='导入后，可在 Figma 画布上直接编辑矢量标注。'
  $('path').textContent=$('path').title=result.path
  $('kind').textContent=result.kind
  $('samClasses').hidden=result.paired
  $('otherClasses').hidden=!result.paired
  $('classId').replaceChildren(...result.classes.map((c,i)=>new Option(c.name+' · 像素值 '+c.value,i+1)))
  $('filter').options[1].hidden=result.paired
  queue(doc?.id||result.last)
}
function dataApi(path,body,binary){
  must(project,'请先打开数据集')
  return api('/datasets/'+project.uid+path,body,binary)
}
async function switchProject(uid){
  await rpc('clean')
  const frame=doc?.frame||null
  note(uid?'正在读取数据集…':'请在 Windows 中选择数据集根目录。选择后将检查文件配对及类别。')
  const result=uid?await api('/datasets/'+uid+'/index'):await api('/datasets/pick',{})
  if(!result){note('已取消，当前数据集未变。');return}
  const changed=(doc?.dataset||project?.uid)!==result.uid
  if(changed)display(await rpc('switch',{frame}))
  activate(result)
  await dataApi('/active',{})
  note(result.kind+' · '+result.items.length+' 张')
}
async function connect(){
  connection('连接中')
  confirmTurn=null
  display(await rpc('info'))
  const list=await api('/datasets')
  connection('本地已连接')
  const uid=doc?.dataset||project?.uid||list[0]?.uid
  recent(list,uid)
  if(!uid){note('请点「打开数据集」选择文件夹。');return}
  activate(await api('/datasets/'+uid+'/index'))
  note('')
}
function allowed(id,from,delta){
  if(consent)return true
  if(confirmTurn?.id===id&&confirmTurn.from===from&&confirmTurn.delta===delta){
    consent=true;confirmTurn=null
    return true
  }
  confirmTurn={id,from,delta}
  const name=rows.find(r=>r.id===id)?.label||id
  note('将导入「'+name+'」。原图和标注会写入 Figma 文件及历史，可能同步至云端并对协作者可见。请确认本次数据集可用于此文件。','warning')
  return false
}
async function turn(delta,frame){
  requireDoc()
  const id=step(delta)
  must(id,delta>0?'已经是当前队列最后一张。':'已经是当前队列第一张。')
  const dirty=await rpc('turn',{frame,id:doc.id})
  reset(true)
  if(dirty){
    confirmTurn=null
    await preview(delta,frame)
    return
  }
  if(allowed(id,frame,delta))await show(id,frame)
}
async function show(id,from){
  must(id,'当前队列已到边界，请切换筛选条件。')
  if(!allowed(id,from))return
  await rpc('clean')
  note('正在生成矢量图层…')
  const [v,bytes]=await Promise.all([dataApi('/native/'+id),dataApi('/image/'+id,undefined,true)])
  display(await rpc('draw',{v,bytes,from}))
  queue(id)
  await dataApi('/visited/'+id,{})
  note('')
}
function step(n){
  let i=rows.findIndex(r=>r.id===doc?.id)
  if(i<0)i=$('files').selectedIndex-n
  return rows[i+n]?.id
}
function requireDoc(){
  must(doc,'请先将图片导入到画布。')
  must(!project||doc.dataset===project.uid,'画框所属数据集已变化，请点「重连」。')
}
async function focus(index){
  requireDoc()
  const node=index===undefined?selectedNode:doc.layers[index]?.node
  must(node,'当前没有实例，请刷新列表。')
  await rpc('focus',{node})
  selectedNode=node
  highlight()
}
function visibility(){
  $('percent').textContent=$('opacity').value+'%'
  $('opacity').style.setProperty('--amount',((+$('opacity').value-5)/95*100)+'%')
  $('toggle').setAttribute('aria-pressed',String(doc?.shown!==false))
  $('toggle').title=doc?.shown===false?'显示标注':'隐藏标注'
  $('toggle').setAttribute('aria-label',$('toggle').title)
}
function view(){
  if(!doc)return
  visibility()
  return rpc('view',{opacity:+$('opacity').value,shown:doc.shown})
}
async function mark(value){
  requireDoc()
  await rpc('clean')
  const next=step(1)
  await dataApi('/status/'+doc.id,{value,dataset:doc.dataset,id:doc.id,rev:doc.rev})
  items.find(r=>r.id===doc.id).status=value
  queue(doc.id)
  if(next)await show(next);else note('已记录，当前队列已到末尾。')
}
async function preview(delta=1,frame){
  requireDoc()
  note('正在按原始分辨率检查实例…')
  const pack=await rpc('prepare')
  must(pack.id===doc.id&&pack.dataset===project?.uid,'画框已变化，请重连。')
  const r=await dataApi('/native/'+pack.id,pack)
  candidate={pack,proof:r.proof,delta,frame}
  $('advance').textContent=delta<0?'同步并上一张':'同步并下一张'
  $('emptyLabel').hidden=!!r.count||!r.deleted;$('empty').checked=false
  $('approval').hidden=false;$('regular').hidden=true
  note('新增 '+r.plus+' px，删除 '+r.minus+' px，改类 '+r.flip+' px。变更 '+r.changed+' 个实例，移除 '+r.deleted+' 个。'+
    (!r.changed&&!r.deleted?'像素与实例未变，仅记录通过。':project.paired?'将写回原 PNG 掩码。':'将同步双掩码、实例与清单。'))
}
async function commit(advance){
  const {pack,proof,delta,frame}=candidate
  if(!$('emptyLabel').hidden&&!$('empty').checked){note('清空标注需先勾选确认。',true);return}
  await rpc('validate')
  const next=step(delta)
  note('正在备份并同步，请暂勿改动画布…')
  must(pack.dataset===project?.uid,'数据集已变化，请重新预检')
  const r=await dataApi('/native/'+pack.id,{...pack,commit:true,proof,empty:$('empty').checked})
  reset()
  try{display(await rpc('saved',{ids:r.ids,rev:r.rev}))}
  catch{throw Error('本地已保存预检版本，但画布随后有变更。请保留它并核对，避免重复覆盖。')}
  items.find(i=>i.id===doc.id).status=r.changed||r.deleted?'已修改':'通过'
  queue(doc.id)
  if(advance&&next)await show(next,frame)
  else note('已同步。可继续修改或切换图片。')
}
command('connect',connect)
command('pick',()=>switchProject())
$('recent').onchange=()=>{
  const uid=$('recent').value
  $('recent').value=project?.uid||''
  if(uid)act(()=>{reset();return switchProject(uid)})
}
command('assignClass',async()=>{
  requireDoc()
  display(await rpc('assign',{cat:Number($('classId').value)}))
  note('已归类，请核对后预检。')
})
command('selfTest',async()=>{
  note('检查原生路径和布尔运算…')
  const result=await rpc('selfTest')
  const counts=[]
  for(const layer of result){
    const bytes=Uint8Array.from(atob(layer.png),c=>c.charCodeAt(0))
    const img=await createImageBitmap(new Blob([bytes],{type:'image/png'}))
    const canvas=document.createElement('canvas')
    canvas.width=img.width;canvas.height=img.height
    const ctx=canvas.getContext('2d')
    ctx.drawImage(img,0,0)
    const pixels=ctx.getImageData(0,0,img.width,img.height).data
    let count=0
    for(let i=3;i<pixels.length;i+=4)if(pixels[i]>=128)count++
    counts.push(count);img.close()
  }
  must(counts.join(',')==='44,1,40','自检像素不符 '+counts.join(','))
  note('画布自检通过 · 孔洞 44 px，单像素 1 px，布尔联合 40 px。')
})
command('load',()=>confirmTurn?.delta?turn(confirmTurn.delta,confirmTurn.from):
  show(confirmTurn?.id||$('files').value,confirmTurn?.from))
command('prev',()=>turn(-1,doc?.frame))
command('next',()=>turn(1,doc?.frame))
command('refresh',async()=>{display(await rpc('info'));note('实例列表已更新。')})
command('fit',()=>rpc('focus'))
command('toggle',async()=>{requireDoc();doc.shown=!doc.shown;await view()})
for(const [id,cat] of [['long',1],['cross',2]])command(id,async()=>{
  requireDoc();display(await rpc('assign',{cat}));note('已归类，请核对后预检。')
})
command('remove',async()=>{requireDoc();display(await rpc('close'));note('已移除标注画框，文件历史中仍可能保留内容。')})
command('preview',preview);command('abort',()=>note('已取消，未写入本地。'))
command('commit',()=>commit(false));command('advance',()=>commit(true))
command('skip',()=>mark('跳过'));command('pass',()=>mark('通过'))
$('instances').onkeydown=e=>{
  if(!doc?.layers.length||!['ArrowUp','ArrowDown','Enter',' '].includes(e.key))return
  e.preventDefault()
  const i=doc.layers.findIndex(row=>row.node===selectedNode)
  const step=e.key==='ArrowDown'?1:e.key==='ArrowUp'?-1:0
  act(()=>{reset();return focus((i+step+doc.layers.length)%doc.layers.length)})
}
$('opacity').oninput=()=>{view()?.catch(e=>note(e.message,true))}
function filterQueue(){
  reset()
  queue(doc?.id||$('files').value)
}
for(const id of ['split','filter','search'])$(id).oninput=filterQueue
$('files').onchange=()=>{reset();updateQueue()}
$('unfilter').onclick=()=>{
  $('split').selectedIndex=0;$('filter').selectedIndex=0;$('search').value=''
  filterQueue()
}
function closeMenu(){
  $('menu').hidden=$('help').hidden=true
  $('more').setAttribute('aria-expanded','false')
}
$('more').onclick=()=>{
  if(!$('help').hidden||!$('menu').hidden)return closeMenu()
  $('menu').hidden=false
  $('more').setAttribute('aria-expanded','true')
}
$('guide').onclick=()=>{$('menu').hidden=true;$('help').hidden=false}
$('closeHelp').onclick=closeMenu
document.addEventListener('pointerdown',e=>{
  if(!e.target.closest('#more,#menu,#help'))closeMenu()
})
document.addEventListener('keydown',e=>{
  if(e.key!=='Escape')return
  if(!$('menu').hidden||!$('help').hidden){e.preventDefault();closeMenu();$('more').focus()}
  else if(!$('tools').hidden){e.preventDefault();$('filters').click()}
})
$('filters').onclick=()=>{
  $('tools').hidden=!$('tools').hidden
  $('filters').setAttribute('aria-expanded',String(!$('tools').hidden))
  if(!$('tools').hidden)$('search').focus()
}
let drag
$('grip').onpointerdown=e=>{
  e.target.setPointerCapture(e.pointerId)
  drag=[e.screenX,e.screenY,innerWidth,innerHeight]
}
window.onpointermove=e=>{
  if(!drag||!(e.buttons&1))return
  send({op:'resize',w:Math.round(drag[2]+e.screenX-drag[0]),h:Math.round(drag[3]+e.screenY-drag[1])})
}
window.onpointercancel=window.onpointerup=()=>drag=null
act(connect)
