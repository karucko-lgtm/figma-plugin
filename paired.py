"""Paired raster datasets. Never synthesize annotation files inside the source tree."""
from pathlib import Path
import io,json
from dataset import (Dataset, require, digest, pack, replace, version, instance_geometry,
                     verify_instances, np, cv2, Image)

def read_mask(blob):
    with Image.open(io.BytesIO(blob)) as image:
        require(image.format=='PNG' and image.mode in ('1','L','P'),'仅支持单通道或索引色 PNG 掩码')
        require('transparency' not in image.info,'含透明像素的掩码需要先确认类别映射')
        return np.asarray(image,dtype=np.uint8)

def encode_like(blob,values):
    with Image.open(io.BytesIO(blob)) as src:
        image=Image.fromarray(values)
        if src.mode=='1':
            require(int(values.max())<=1,'1 位掩码的值超出范围')
            image=Image.fromarray(values*255).convert('1')
        if src.mode=='P':
            image.putpalette(src.getpalette())
        buf=io.BytesIO()
        image.save(buf,format='PNG',compress_level=2)
        data=buf.getvalue()
    require(np.array_equal(read_mask(data),values),'掩码编码回读失败')
    return data

def files(folder,extensions):
    found={}
    for p in folder.rglob('*'):
        if p.suffix.lower() not in extensions or not p.is_file():continue
        require(p.resolve()==p and not p.is_symlink(),'请勿使用链接文件')
        key=p.relative_to(folder).with_suffix('').as_posix().casefold()
        require(key not in found,'存在同名图片或掩码 '+key)
        found[key]=p
    return found

def match(images,folder):
    available=files(folder,{'.png'})
    pairs={}
    for stem in images:
        choices=[available[stem+s] for s in ('','_mask','_mask_line','_mask_class','_label') if stem+s in available]
        require(len(choices)==1,'找不到唯一对应的 PNG 掩码：'+stem)
        pairs[stem]=choices[0]
    require(len(set(pairs.values()))==len(images)==len(available),'图片与 PNG 掩码没有一一配对，请核对目录')
    return pairs

def components(mask,classes):
    layers=[]
    for c in np.unique(mask):
        if not c:continue
        n,labels,stats,_=cv2.connectedComponentsWithStats((mask==c).astype('uint8'),8)
        require(len(layers)+n-1<=3000,'连通区域超过 3000 个，请检查掩码噪点')
        for i,(x,y,w,h,_) in enumerate(stats[1:],1):
            yy,xx=np.where(labels[y:y+h,x:x+w]==i)
            r=dict(id=len(layers),class_id=int(c)-1,class_name=classes[c-1]['name'])
            layers.append(instance_geometry(r,xx+x,yy+y))
    return layers

class Paired(Dataset):
    def __init__(self,base,state):
        self.storage(base,state)
        self.rows={}
        self.pairs={}
        self.issues={}
        self.geo=self.state/'geometry'
        self.geo.mkdir(exist_ok=True)
        images=files(self.base/'images',{'.jpg','.jpeg','.png'})
        require(images,'images 中没有找到 JPG 或 PNG')
        dual=(self.base/'masks_class').is_dir() and (self.base/'masks').is_dir()
        folder='masks_class' if (self.base/'masks_class').is_dir() else 'masks'
        masks=match(images,self.base/folder)
        lines=match(images,self.base/'masks') if dual else {}
        for stem,p in sorted(images.items()):
            label=p.relative_to(self.base/'images').as_posix()
            k=digest(stem.encode())[:32]
            self.pairs[k]=([lines[stem]] if dual else [])+[masks[stem],p]
            split=stem.split('/')[0]
            self.rows[k]=dict(split=split if split in ('train','val','test') else '',label=label)
            self.issues[k]=[]
        self.recover()
        # Look at all masks, including the last one. A rare class must never be
        # discarded because the first images happen to be empty or binary.
        values=set()
        binary=set()
        for k,paths in self.pairs.items():
            with Image.open(paths[-1]) as im:
                size=im.size
            for j,p in enumerate(paths[:-1]):
                with Image.open(p) as m:
                    require(m.size==size and m.format=='PNG' and m.mode in ('L','P','1') and 'transparency' not in m.info,
                            '掩码格式或尺寸不匹配：'+p.name)
                    dest=values if j==len(paths)-2 else binary
                    dest.update((1 if m.mode=='1' else v) for _,v in m.getcolors(256) if v)
        schema=self.state/'classes.json'
        old=json.loads(schema.read_bytes()) if schema.exists() else {}
        require(not old or old['folder']==folder and old['dual']==dual,'该目录的掩码结构已经改变，请使用独立数据集目录')
        require(len(binary)<=1 and binary<={1,255},'masks 中的二值掩码编码不统一')
        self.line=next(iter(binary),old.get('line',255))
        if old:
            require(values<=set(old['values']) and self.line==old['line'],'标签值已变化，请检查数据集或另选目录')
            values=set(old['values'])
        if not values:
            with Image.open(next(iter(masks.values()))) as m:
                values={1 if folder=='masks_class' or m.mode in ('P','1') else 255}
        require(len(values)<=255,'最多支持 255 个前景标签')
        self.classes=[dict(value=v,name='前景' if len(values)==1 else '类别 '+str(v)) for v in sorted(values)]
        self.kind=('双掩码' if dual else '二值 PNG' if len(values)==1 else '多类别 PNG')
        self.lut=np.zeros(256,np.uint8)
        self.values=np.array([0]+sorted(values),np.uint8)
        self.lut[self.values]=np.arange(len(values)+1,dtype=np.uint8)
        if not old:replace(schema,pack(dict(folder=folder,dual=dual,line=self.line,values=sorted(values))))
        self.snapshot(next(iter(self.rows)))

    def paths(self,k):
        require(k in self.pairs,'图像不存在')
        return [self.safe(p.relative_to(self.base)) for p in self.pairs[k]]

    def image(self,k):
        return self.paths(k)[-1]

    def output_paths(self,k):
        paths=self.paths(k)[:-1]
        geo=self.geo/(k+'.json')
        require(geo.resolve()==geo and not geo.is_symlink(),'实例缓存路径异常')
        return paths+[geo]

    def snapshot(self,k):
        paths=self.output_paths(k)
        blobs=[p.read_bytes() for p in paths[:-1]]
        raw=read_mask(blobs[-1])
        mask=self.lut[raw]
        require(np.array_equal(self.values[mask],raw),'发现未识别的类别值')
        with Image.open(self.image(k)) as im:
            require(im.size==mask.shape[::-1],'图像与掩码尺寸不同')
        if len(blobs)>1:
            require(np.array_equal(read_mask(blobs[0]),(mask>0)*self.line),'二值掩码和类别掩码不一致')
        geo=paths[-1]
        saved=geo.read_bytes() if geo.exists() else b''
        cached=json.loads(saved) if saved else {}
        if cached.get('version')==version(blobs):
            meta=cached['meta']
        else:
            meta=dict(image_id=k,width=mask.shape[1],height=mask.shape[0],instances=components(mask,self.classes))
        blobs.append(saved)
        return dict(paths=paths,blobs=blobs,mask=mask,meta=meta,rev=version(blobs))

    def save(self,k,rev,raw,empty=False,*,native=None):
        with self.lock:
            s=self.snapshot(k)
            require(s['rev']==rev,'本地掩码已更新，请重新加载')
            new=np.frombuffer(raw,np.uint8).reshape(s['mask'].shape)
            require(new.max()<=len(self.classes) and (empty or new.any()),'非法类别或未经确认清空')
            verify_instances(native,new)
            out=[]
            if len(s['paths'])==3:
                out.append(encode_like(s['blobs'][0],(new>0).astype(np.uint8)*self.line))
            out.append(encode_like(s['blobs'][-2],self.values[new]))
            out.append(pack(dict(version=version(out),meta=native)))
            self.write(k,s,out)
            self.status(k,'已修改')
            return version(out)

    def write(self,k,s,out):
        if not s['blobs'][-1] and not s['paths'][-1].exists():
            s['paths'][-1].touch(exist_ok=False)
        self.commit(k,s,out)

    def restore(self,k,stamp,rev):
        with self.lock:
            require(stamp in self.history(k),'版本不存在')
            s=self.snapshot(k)
            require(s['rev']==rev,'本地掩码已变化')
            root=self.state/k/stamp
            rec=json.loads((root/'record.json').read_bytes())
            out=[(root/str(i)).read_bytes() for i in range(len(s['paths']))]
            require(list(map(digest,out))==rec['before'],'备份损坏')
            self.write(k,s,out)
            self.status(k,'待审')
