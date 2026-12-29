"""Native Figma frames <-> exact instance masks. Coordinates are pixel edges."""
import base64, binascii, io
from collections import defaultdict
import numpy as np
from PIL import Image
from dataset import rebuild, verify_instances, require, instance_geometry, finalize, digest, pack

def outline(r):
    # Cancel shared edges using the parity of horizontal run endpoints.
    # Clockwise outer boundaries and counter-clockwise holes in screen coordinates.
    x0,y0,_,_=r['bbox']
    horizontal=defaultdict(dict)
    edges=defaultdict(list)
    for x,y,n in r['runs_xyw']:
        x-=x0
        y-=y0
        right=x+n
        edges[(x,y+1)].append((x,y))
        edges[(right,y)].append((right,y+1))
        for row,s in ((y,1),(y+1,-1)):
            d=horizontal[row]
            d[x]=d.get(x,0)+s
            d[right]=d.get(right,0)-s
    for y,events in horizontal.items():
        level=0
        for x in sorted(events):
            if level==1:edges[(prev,y)].append((x,y))
            if level==-1:edges[(x,y)].append((prev,y))
            level+=events[x]
            prev=x
    paths=[]
    while edges:
        first=next(iter(edges))
        cur=first
        ring=[cur]
        while True:
            choices=edges[cur]
            if len(choices)>1 and len(ring)>1:
                a=ring[-2]
                dx,dy=cur[0]-a[0],cur[1]-a[1]
                choices.sort(key=lambda p:dx*(p[1]-cur[1])-dy*(p[0]-cur[0]))
            nxt=choices.pop()
            if not choices:del edges[cur]
            if len(ring)>1 and (ring[-2][0]==cur[0]==nxt[0] or ring[-2][1]==cur[1]==nxt[1]):
                ring.pop()
            if nxt==first:break
            ring.append(nxt)
            cur=nxt
        paths.append('M '+' L '.join(f'{x} {y}' for x,y in ring)+' Z')
    return ' '.join(paths)

def source(db,k):
    s=db.snapshot(k)
    masks=s['mask']
    meta=s['meta']
    if not all('runs_xyw' in r for r in meta['instances']):
        meta=rebuild(meta,masks,masks)
    verify_instances(meta,masks)
    return s,meta

def describe(db,k):
    s,m=source(db,k)
    problems=dict(db.issues[k])
    layers=[dict(id=r['id'],cat=r['class_id']+1,box=r['bbox'],path=outline(r),
                 reason=problems.get(r['id'],'') or r.get('fail_reason','')) for r in m['instances']]
    layers.sort(key=lambda a:not a['reason'])
    return dict(id=k,rev=s['rev'],w=m['width'],h=m['height'],layers=layers,history=db.history(k),
                classes=db.classes,label=db.rows[k].get('label',k),dataset=getattr(db,'uid','legacy'),
                imageDigest=digest(db.image(k).read_bytes()))

def exported(layer,record,shape):
    x,y=layer.get('x'),layer.get('y')
    require(type(x)==type(y)==int and min(x,y)>=0,'图层位置无效')
    try:
        b=base64.b64decode(layer.get('png',''),validate=True)
        with Image.open(io.BytesIO(b)) as p:
            require(p.format=='PNG' and 'A' in p.getbands() and x+p.width<=shape[1] and y+p.height<=shape[0],
                    '导出必须是原尺寸范围内的透明 PNG')
            yy,xx=np.where(np.asarray(p.getchannel('A'))>=128)
    except (OSError,binascii.Error) as e:
        raise ValueError('图层 PNG 解码失败') from e
    require(len(xx)>0,'图层为空或过细，请检查填充、描边和透明度，删除不需要的空层')
    return instance_geometry(record,xx+x,yy+y)

def apply(db,k,payload):
    if hasattr(db,'uid'):
        require(payload.get('dataset')==db.uid and payload.get('id')==k,'画框与目标数据集或图像不匹配，已阻止写入')
    s,m=source(db,k)
    require(s['rev']==payload.get('rev'),'本地标注已更新。请保留当前工作，重新加载后核对。')
    require(payload.get('imageDigest')==digest(db.image(k).read_bytes()),'原图已变化，请重新加载')
    old=s['mask']
    records={r['id']:r for r in m['instances']}
    next_id=max(records,default=-1)+1
    data=payload.get('layers')
    require(isinstance(data,list) and len(data)<=3000,'图层列表无效')
    out=[]
    ids=[]
    seen=set()
    changed=0
    for layer in data:
        cat=layer.get('cat')
        old_id=layer.get('id')
        require(type(cat)==int and 1<=cat<=len(db.classes),'未指定有效类别')
        if old_id is None:
            r=dict(id=next_id,group='crack',subtype='line',refine_status='manual_new',fail_reason='')
            next_id+=1
        else:
            require(old_id in records and old_id not in seen,'实例 ID 冲突，请重新载入')
            seen.add(old_id)
            r=records[old_id]
        ids.append(r['id'])
        orig=r.get('class_id')
        if 'png' in layer:
            r=exported(layer,r,old.shape)
        else:
            require(old_id is not None,'新增实例缺少导出图形')
        if orig!=cat-1 or r['runs_xyw']!=records[old_id]['runs_xyw']:changed+=1
        name=db.classes[cat-1]['name']
        if db.kind.startswith('SAM'):name+='裂缝(LF)'
        out.append(dict(r,class_id=cat-1,class_name=name))
    deleted=len(records)-len(seen)
    labels=np.zeros_like(old)
    for r in sorted(out,key=lambda a:a['class_id']):
        for x,y,w in r['runs_xyw']:labels[y,x:x+w]=r['class_id']+1
    plus=int(np.count_nonzero((old==0)&(labels!=0)))
    minus=int(np.count_nonzero((old!=0)&(labels==0)))
    flip=int(np.count_nonzero((old!=0)&(labels!=0)&(old!=labels)))
    proof=digest(pack([getattr(db,'uid','legacy'),k,s['rev'],[(r['id'],r['class_id'],r['runs_xyw']) for r in out]]))
    result=dict(plus=plus,minus=minus,flip=flip,changed=changed,deleted=deleted,count=len(out),ids=ids,
                proof=proof,rev=s['rev'])
    if payload.get('commit'):
        require(payload.get('proof')==proof,'预检后画布有变化，请重新检查')
        if changed or deleted:
            result['rev']=db.save(k,s['rev'],labels.tobytes(),payload.get('empty') is True,
                                  native=finalize(m,out,labels))
        else:db.status(k,'通过')
    return result
