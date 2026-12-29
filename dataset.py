"""Crack01 storage. Only derived annotations for one image are writable."""
import csv, io, json, hashlib, os, re, sqlite3, threading, uuid, time
from pathlib import Path
from contextlib import closing
import numpy as np
from PIL import Image, ImageDraw
import cv2

def require(ok, msg):
    if not ok: raise ValueError(msg)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def version(parts):
    return digest(''.join(map(digest,parts)).encode())

def pack(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode()

def encode(a):
    f=io.BytesIO()
    Image.fromarray(a).save(f,format='PNG',compress_level=2)
    return f.getvalue()

def decode(b,shape):
    with Image.open(io.BytesIO(b)) as m:
        require(m.format=='PNG' and m.mode=='L' and m.size==shape[::-1],'掩码的格式、通道或尺寸异常')
        return np.array(m)

def raster(inst,shape,original=False):
    out=np.zeros(shape,np.uint8)
    if not original and 'runs_xyw' in inst:
        for x,y,w in inst['runs_xyw']:
            require(0<=y<shape[0] and 0<=x<x+w<=shape[1],'实例像素越界')
            out[y,x:x+w]=1
    else:
        pts=inst.get('orig_polygon_yolo' if original else 'polygon')
        if pts:
            image=Image.fromarray(out)
            ImageDraw.Draw(image).polygon([tuple(pt) for pt in pts],1)
            out=np.array(image)
    return out

def rebuild(meta,old,new):
    # Reconcile the old geometry with authoritative PNG pixels. Preserve
    # underlying longitudinal pixels where a transverse overlap was recorded.
    shape=new.shape
    records=meta['instances']
    nextid=max([int(r['id']) for r in records]+[-1])+1
    result=[]
    for value in (1,2):
        sources=[r for r in records if r['class_id']==value-1]
        previous=len(sources)
        target=(new==value)
        owners=np.zeros(shape,np.int32)
        for i,r in enumerate(sources,1):
            a=raster(r,shape).astype(bool)
            if value==1:
                target |= (a & (old==2) & (new==2))
            owners[a & target]=i
        # New isolated strokes get fresh IDs. Associate extensions only
        # within a component, using the closest surviving seed.
        n,labels,stats,_=cv2.connectedComponentsWithStats(target.astype('uint8'),8)
        for label,(x,y,w,h,area) in enumerate(stats[1:],1):
            region=np.s_[y:y+h,x:x+w]
            part=labels[region]==label
            local=owners[region]
            unknown=part & (local==0)
            if not unknown.any(): continue
            ids=np.unique(local[part & (local>0)])
            if len(ids)==0:
                if previous and np.any(part & (old[region]==value)):
                    def distance(r):
                        a,b,c,d=r['bbox']
                        return max(0,a-x-w,x-a-c)**2+max(0,b-y-h,y-b-d)**2
                    local[unknown]=1+min(range(previous),key=lambda j:distance(sources[j]))
                    continue
                sources.append(dict(id=nextid,class_id=value-1,class_name=['纵向裂缝(LF)','横向裂缝(LF)'][value-1],
                                    group='crack',subtype='line',refine_status='manual_new',fail_reason=''))
                nextid+=1
                local[unknown]=len(sources)
            elif len(ids)==1: local[unknown]=ids[0]
            else:
                seed=part & (local>0)
                _,idx=cv2.distanceTransformWithLabels((~seed).astype('uint8'),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
                lut=np.zeros(idx.max()+1,np.int32)
                lut[idx[seed]]=local[seed]
                local[unknown]=lut[idx[unknown]]
        ys,xs=np.where(owners)
        owners_at=owners[ys,xs]
        for i,r in enumerate(sources,1):
            sel=owners_at==i
            if not sel.any(): continue
            xx,yy=xs[sel],ys[sel]
            result.append(instance_geometry(r,xx,yy))
    return finalize(meta,result,new)

def instance_geometry(r,xx,yy):
    x,y=int(xx.min()),int(yy.min())
    w,h=int(xx.max())-x+1,int(yy.max())-y+1
    cut=np.zeros((h,w),np.uint8)
    cut[yy-y,xx-x]=1
    contours,_=cv2.findContours(cut,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE,offset=(x,y))
    paths=[c[:,0,:].tolist() for c in sorted(contours,key=lambda c:abs(cv2.contourArea(c)),reverse=True)]
    starts=np.r_[0,np.where((np.diff(yy)!=0)|(np.diff(xx)!=1))[0]+1]
    runs=np.column_stack([xx[starts],yy[starts],np.diff(np.r_[starts,len(xx)])]).tolist()
    main=paths[0]
    if len(main)<3: main=main+[main[-1]]*(3-len(main))
    return dict(r,polygon=main,contours=paths,runs_xyw=runs,bbox=[x,y,w,h],area_px=len(xx),
                annotation_source='manual_sync')

def finalize(meta,result,new):
    result.sort(key=lambda r:r['id'])
    a=sum(r['class_id']==0 for r in result)
    meta.update(instances=result,n_longitudinal=a,n_transverse=len(result)-a,has_crack=bool(result),
                is_empty_mask=not result,manual_revision=dict(timestamp=time.time(),encoding='runs_xyw',n_instances=len(result),
                n_mask_pixels=int(np.count_nonzero(new)),mask_ratio=float(np.count_nonzero(new)/new.size)))
    for k in ('n_instances','n_mask_pixels','mask_ratio'):
        if k in meta:meta[k]=meta['manual_revision'][k]
    return meta

def verify_instances(meta,mask):
    rebuilt=np.zeros_like(mask)
    for r in sorted(meta['instances'],key=lambda r:r['class_id']):
        a=raster(r,mask.shape)
        require(int(a.sum())==r['area_px'] and list(cv2.boundingRect(a))==r['bbox'],'实例面积或边界框校验失败')
        rebuilt[a>0]=r['class_id']+1
    require(np.array_equal(mask,rebuilt),'实例与掩码不一致')

def replace(path,blob):
    tmp=path.with_name('.crackrefine-'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('xb') as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

class Dataset:
    classes=[dict(value=1,name='纵向'),dict(value=2,name='横向')]
    kind='SAM · 双掩码与实例'
    def storage(self,base,state):
        self.base=Path(base).resolve(strict=True)
        self.state=Path(state).resolve()
        require(not self.state.is_relative_to(self.base),'备份目录必须在数据集之外')
        self.state.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.db=self.state/'progress.db'
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('create table if not exists progress(id text primary key,status text,t real)')
            db.commit()
    def __init__(self,base,state):
        self.storage(base,state)
        self.manifest=self.safe('manifest.csv')
        data=self.manifest.read_bytes()
        lines=data.splitlines(keepends=True)
        self.fields=next(csv.reader([lines[0].decode('utf-8-sig')]))
        self.rows={}
        self.indices={}
        for n,line in enumerate(lines[1:],1):
            r=dict(zip(self.fields,next(csv.reader([line.decode('utf8')])),strict=True))
            key=r['image_id']
            require(re.fullmatch(r'[\w.-]+',key) and not key.endswith('.') and key not in self.rows,'清单 ID 异常')
            self.rows[key]=r
            self.indices[key]=n
        require(self.rows and set('image_id image_path mask_path mask_class_path instances_path width height split n_instances n_longitudinal n_transverse has_crack is_empty_mask n_mask_pixels mask_ratio'.split())<=set(self.fields),'manifest.csv 缺少 SAM 标注字段或没有样本')
        self.recover()
        self.issues={key:[] for key in self.rows}
        if not (self.base/'refine_log.csv').exists():return
        with self.safe('refine_log.csv').open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                if r['refine_status']=='kept_baseline_review' and r['image_id'] in self.rows:
                    self.issues[r['image_id']].append([int(r['instance_id']),r['fail_reason']])
    def safe(self,name):
        file=self.base/name
        require(file.resolve(strict=True)==file and file.is_file() and not file.is_symlink(),'文件路径异常')
        return file
    def paths(self,key):
        require(key in self.rows,'图像不存在')
        r=self.rows[key]
        expected=[f'masks/{key}_mask_line.png',f'masks_class/{key}_mask_class.png',f'instances/{key}.json',f'images/{key}.jpg']
        if r['image_path'].endswith('.png'):expected[3]=f'images/{key}.png'
        require(expected==[r[k].replace('\\','/') for k in ('mask_path','mask_class_path','instances_path','image_path')],'清单路径与编号不匹配')
        return [self.safe(name) for name in expected]
    def image(self,key):
        return self.paths(key)[3]
    def status(self,key,value):
        require(key in self.rows and value in ['通过','跳过','已修改','待审'],'非法进度')
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('replace into progress values (?,?,?)',(key,value,time.time()))
            db.commit()
    def listing(self):
        with closing(sqlite3.connect(self.db)) as db:
            s=dict(db.execute('select id,status from progress order by t desc'))
        return dict(last=next(iter(s),None),items=[dict(id=k,split=r['split'],issues=self.issues[k],status=s.get(k,'待审')) for k,r in self.rows.items()])
    def snapshot(self,key):
        paths=self.paths(key)
        manifest=self.safe('manifest.csv').read_bytes()
        lines=manifest.splitlines(keepends=True)
        require(next(csv.reader([lines[0].decode('utf-8-sig')]))==self.fields,'清单表头变化，请重启服务')
        row=lines[self.indices[key]]
        values=dict(zip(self.fields,next(csv.reader([row.decode()])),strict=True))
        require(all(values[k]==self.rows[key][k] for k in ['image_id','width','height','image_path','mask_path','mask_class_path','instances_path']),'清单已变动，请重启服务')
        blobs=[p.read_bytes() for p in paths[:3]]
        meta=json.loads(blobs[2])
        shape=int(values['height']),int(values['width'])
        with Image.open(paths[3]) as im:
            require(im.size==shape[::-1] and meta['image_id']==key and (meta['height'],meta['width'])==shape,'图像和实例不匹配')
        line,c=[decode(b,shape) for b in blobs[:2]]
        require(c.max()<=2 and np.array_equal(line,(c>0).astype('uint8')*255),'两套掩码冲突，禁止写入')
        return dict(paths=paths[:3]+[self.manifest],blobs=blobs+[manifest],meta=meta,mask=c,row=values,
                    rev=version(blobs+[row]),lines=lines)
    def save(self,key,rev,raw,empty=False,*,native=None):
        with self.lock:
            snap=self.snapshot(key)
            require(snap['rev']==rev,'文件已由其他程序修改，请重新加载')
            old=snap['mask']
            require(len(raw)==old.size,'掩码尺寸错误')
            new=np.frombuffer(raw,dtype=np.uint8).reshape(old.shape)
            require(new.max()<=2,'非法类别')
            require(empty or new.any(),'清空全部标注需要单独确认')
            if native is None and np.array_equal(new,old):return rev
            meta=native if native is not None else rebuild(snap['meta'],old,new)
            output=[encode((new>0).astype('uint8')*255),encode(new),pack(meta)]
            require(np.array_equal(decode(output[1],old.shape),new) and np.array_equal(decode(output[0],old.shape),(new>0)*255),'PNG 校验失败')
            verify_instances(json.loads(output[2]),new)
            row=snap['row']
            row.update(n_longitudinal=meta['n_longitudinal'],n_transverse=meta['n_transverse'],n_instances=len(meta['instances']),
                       has_crack=int(bool(meta['instances'])),is_empty_mask=int(not meta['instances']),
                       n_mask_pixels=int(np.count_nonzero(new)),mask_ratio=f'{np.count_nonzero(new)/new.size:.9f}')
            f=io.StringIO(newline='')
            csv.DictWriter(f,self.fields,lineterminator='\r\n' if snap['lines'][0].endswith(b'\r\n') else '\n').writerow(row)
            newrow=f.getvalue().encode()
            snap['lines'][self.indices[key]]=newrow
            self.commit(key,snap,output+[b''.join(snap['lines'])])
            self.status(key,'已修改')
            return version(output+[newrow])
    def commit(self,key,snap,out):
        require(len(out)==len(snap['blobs'])==len(snap['paths']),'保存文件数量不一致')
        journal=self.state/'pending.json'
        require(not journal.exists(),'存在未恢复事务，请重启服务检查')
        root=self.state/key/(str(time.time_ns())+'-'+uuid.uuid4().hex[:8])
        root.mkdir(parents=True)
        for n,b in enumerate(snap['blobs']):
            (root/str(n)).write_bytes(b)
        rec=dict(key=key,stamp=root.name,before=list(map(digest,snap['blobs'])),after=list(map(digest,out)))
        (root/'record.json').write_bytes(pack(rec))
        require(all(digest((root/str(i)).read_bytes())==h for i,h in enumerate(rec['before'])),'备份校验失败')
        replace(journal,pack(rec))
        try:
            for i,(p,b) in enumerate(zip(snap['paths'],out)):
                require(self.output_paths(key)[i]==p and digest(p.read_bytes())==rec['before'][i],'写入冲突')
                if rec['before'][i]!=rec['after'][i]:replace(p,b)
            require(all(p.read_bytes()==b for p,b in zip(snap['paths'],out)),'落盘校验失败')
            journal.unlink()
        except Exception:
            self.recover()
            raise
        (root/'done').touch()
    def output_paths(self,key):
        return self.paths(key)[:3]+[self.safe('manifest.csv')]
    def recover(self):
        journal=self.state/'pending.json'
        if not journal.exists():return
        rec=json.loads(journal.read_bytes())
        key=rec['key']
        root=self.state/key/rec['stamp']
        for i,p in enumerate(self.output_paths(key)):
            current=digest(p.read_bytes())
            if current==rec['before'][i]:continue
            require(current==rec['after'][i],'恢复时发现外部修改，已停止，请检查备份')
            original=(root/str(i)).read_bytes()
            require(digest(original)==rec['before'][i],'备份损坏')
            replace(p,original)
        journal.unlink()
    def history(self,key):
        require(key in self.rows,'未知编号')
        return sorted([d.name for d in (self.state/key).glob('*') if (d/'done').exists()],reverse=True)
    def restore(self,key,stamp,rev):
        with self.lock:
            require(stamp in self.history(key),'版本不存在')
            snap=self.snapshot(key)
            require(snap['rev']==rev,'文件已变化，请重新加载')
            root=self.state/key/stamp
            rec=json.loads((root/'record.json').read_bytes())
            original=[(root/str(i)).read_bytes() for i in range(4)]
            require(list(map(digest,original))==rec['before'],'备份损坏')
            n=self.indices[key]
            row=original[-1].splitlines(keepends=True)[n]
            require(next(csv.reader([row.decode()]))[0]==key,'旧清单顺序变化')
            snap['lines'][n]=row
            self.commit(key,snap,original[:3]+[b''.join(snap['lines'])])
            self.status(key,'待审')
