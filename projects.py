"""Directory selection and dataset-scoped Figma APIs. No process-global active dataset."""
from pathlib import Path
import os,sys,threading,json,subprocess,csv
from fastapi.responses import FileResponse
from dataset import Dataset,require,digest,pack,replace
from paired import Paired
import native_masks

def choose():
    result=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('folder_picker.py'))],
        capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=600)
    require(result.returncode==0,'无法打开 Windows 文件夹选择器，请检查本机 Python 的 Tk 组件')
    return result.stdout.decode('utf8').strip()

def detect(base):
    if (base/'manifest.csv').is_file():
        require(all((base/p).is_dir() for p in ['images','instances','masks','masks_class']),
                '发现 manifest.csv，但缺少 SAM 的 images、masks、masks_class 或 instances 目录')
        return Dataset
    if (base/'instances').exists():
        raise ValueError('发现 instances 但没有 SAM 清单，已阻止只改掩码造成数据不一致')
    if (base/'labels').is_dir() or (base/'data.yaml').exists():
        raise ValueError('检测到 YOLO / labels 目录，当前仅支持 SAM 与 PNG 掩码格式')
    if (base/'annotations').is_dir() or any(base.glob('*coco*.json')):
        raise ValueError('检测到 annotations / COCO 标注，暂不支持直接写回')
    if any((base/'images').glob('*.json')) or any(base.glob('*labelme*.json')):
        raise ValueError('检测到 JSON / LabelMe 标注，暂不支持直接写回')
    require((base/'images').is_dir() and any((base/n).is_dir() for n in ['masks','masks_class']),
            '请选择包含 images 和 masks 或 masks_class 的数据集根目录')
    return Paired

class Catalog:
    def __init__(self,root,default=None,picker=choose):
        self.root=Path(root).resolve()
        self.file=self.root/'datasets.json'
        self.picker=picker
        self.lock=threading.RLock()
        self.picking=threading.Lock()
        self.cache={}
        self.records=json.loads(self.file.read_bytes()) if self.file.exists() else {}
        # Preserve the first installation's original dataset ID and state directory.
        original=self.records.get('legacy',{}).get('path') or default
        self.default=Path(original).resolve() if original else None
        if self.default:
            self.records.setdefault('legacy',dict(path=str(self.default),name=self.default.name,kind=Dataset.kind))

    def uid(self,path):
        if path==self.default:return 'legacy'
        return digest(os.path.normcase(str(path)).encode('utf8'))

    def recent(self):
        with self.lock:
            return [dict(uid=key,**value) for key,value in self.records.items()]

    def remember(self,uid):
        with self.lock:
            require(uid in self.records,'未注册的数据集')
            records={uid:self.records[uid],**self.records}
            replace(self.file,pack(records))
            self.records=records

    def pick(self):
        require(self.picking.acquire(False),'已有文件夹选择窗口，请先完成选择')
        try:
            selected=self.picker()
            if not selected:return None
            base=Path(selected).resolve(strict=True)
            require(base.is_dir() and not str(base).startswith(chr(92)*2),'请选择本地数据集文件夹')
            uid=self.uid(base)
            self.open(uid,base)
            return self.index(uid)
        finally:self.picking.release()

    def open(self,uid,selected=None):
        with self.lock:
            if selected is None:
                require(uid in self.records,'请通过「打开数据集」重新选择该文件夹')
                selected=Path(self.records[uid]['path'])
            require(selected.is_dir() and selected.resolve()==selected and self.uid(selected)==uid,
                    '数据集目录不存在或路径已变化，请重新选择')
            if uid in self.cache:return self.cache[uid]
            adapter=detect(selected)
            state=self.root/'state' if uid=='legacy' else self.root/'dataset-state'/uid
            require(not self.root.is_relative_to(selected),'请选择数据集本身，不要选择上级项目目录')
            db=adapter(selected,state)
            if adapter==Dataset:
                db.snapshot(next(iter(db.rows)))
            db.uid=uid
            record=dict(path=str(selected),name=selected.name,kind=db.kind)
            prev=self.records.get(uid)
            require(not prev or prev['kind']==db.kind,'该目录的标注格式已改变，为保护历史记录请使用新目录')
            if prev!=record:
                records={**self.records,uid:record}
                replace(self.file,pack(records))
                self.records=records
            self.cache[uid]=db
            return db

    def index(self,uid):
        db=self.open(uid)
        with db.lock:
            listing=db.listing()
            for row in listing['items']:
                row['label']=db.rows[row['id']].get('label',row['id'])
            last=db.state/'last.txt'
            if last.is_file():
                key=last.read_text(encoding='utf8')
                if key in db.rows:listing['last']=key
            return dict(**listing,uid=uid,**self.records[uid],classes=db.classes,
                        paired=isinstance(db,Paired),recent=self.recent())

def register(app,catalog):
    @app.get('/datasets')
    def recent():return catalog.recent()
    @app.post('/datasets/pick')
    def pick():return catalog.pick()
    @app.get('/datasets/{uid}/index')
    def index(uid:str):return catalog.index(uid)
    @app.post('/datasets/{uid}/active')
    def active(uid:str):
        catalog.remember(uid)
        return True
    @app.get('/datasets/{uid}/native/{k}')
    def native(uid:str,k:str):
        db=catalog.open(uid)
        with db.lock:return native_masks.describe(db,k)
    @app.get('/datasets/{uid}/image/{k}')
    def image(uid:str,k:str):return FileResponse(catalog.open(uid).image(k))
    @app.post('/datasets/{uid}/native/{k}')
    def save(uid:str,k:str,payload:dict):
        db=catalog.open(uid)
        with db.lock:return native_masks.apply(db,k,payload)
    @app.post('/datasets/{uid}/visited/{k}')
    def visited(uid:str,k:str):
        db=catalog.open(uid)
        with db.lock:
            require(k in db.rows,'图像不存在')
            replace(db.state/'last.txt',k.encode('utf8'))
            return True
    @app.post('/datasets/{uid}/status/{k}')
    def status(uid:str,k:str,payload:dict):
        db=catalog.open(uid)
        with db.lock:
            require(payload.get('dataset')==uid and payload.get('id')==k and
                    payload.get('rev')==db.snapshot(k)['rev'],'画框来源或版本不匹配，请重新载入')
            db.status(k,payload.get('value'))
            return True
    async def bad_source(request,exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({'detail':'目录或标注文件无法读取，请检查格式及权限。'+str(exc)[:180]},409)
    for error in (OSError,KeyError,IndexError,csv.Error,subprocess.TimeoutExpired):
        app.add_exception_handler(error,bad_source)
