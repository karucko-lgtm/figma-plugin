"""All datasets, progress, and backups used here are temporary."""
from pathlib import Path
from tempfile import TemporaryDirectory
import server,projects,native_masks as native
from dataset import np, Image
from verify_native import png,checked
from unittest.mock import patch
import dataset

def sample(root,values,mode='L',dual=False):
    for folder in (['images','masks','masks_class'] if dual else ['images','masks']):
        (root/folder/'train').mkdir(parents=True)
    img=Image.new('RGB',(32,24))
    img.save(root/'images/train/同名 01.jpg')
    raw=np.zeros((24,32),np.uint8)
    for i,v in enumerate(values):
        raw[3*i:3*i+2,2:7]=v
    mask=Image.fromarray(raw)
    if mode=='P':mask.putpalette([i for i in range(256) for _ in range(3)])
    if mode=='1':mask=mask.convert('1')
    if dual:
        Image.fromarray((raw>0).astype('uint8')*255).save(root/'masks/train/同名 01_mask_line.png')
    mask.save(root/('masks_class' if dual else 'masks')/'train/同名 01_mask.png')

def check(db):
    k=next(iter(db.rows))
    before=db.snapshot(k)
    im=db.image(k).read_bytes()
    desc=native.describe(db,k)
    assert desc['label']=='train/同名 01.jpg'
    layers=[dict(id=r['id'],cat=r['cat']) for r in desc['layers']]
    payload=dict(dataset=db.uid,id=k,rev=desc['rev'],imageDigest=desc['imageDigest'],layers=layers)
    result=native.apply(db,k,payload)
    assert not any(result[f] for f in ('changed','plus','minus','flip','deleted'))
    layers.append(dict(id=None,cat=len(db.classes),png=png(np.ones((2,2),np.uint8)),x=21,y=18))
    result=checked(db,k,payload)
    assert db.image(k).read_bytes()==im
    after=db.snapshot(k)
    assert result['rev']==after['rev'] and after['mask'][18,21]==len(db.classes)
    with Image.open(db.paths(k)[-2]) as img:
        assert np.asarray(img,dtype=np.uint8)[18,21]==db.classes[-1]['value']
    assert len(db.history(k))==1
    db.restore(k,db.history(k)[0],result['rev'])
    assert before['blobs']==db.snapshot(k)['blobs']
    return payload

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    state=root/'app'
    state.mkdir()
    pick=[]
    catalog=projects.Catalog(state,picker=lambda:pick.pop(0))
    assert catalog.recent()==[]
    for i,(values,mode,dual) in enumerate([([255],'L',False),([255],'L',False),([1],'L',False),
                    ([3,7,23],'P',False),([1,2,3],'L',True),([255],'1',False),([],'L',False)]):
        path=root/str(i)/'相同目录名'
        sample(path,values,mode,dual)
        pick.append(str(path))
        index=catalog.pick()
        db=catalog.open(index['uid'])
        k=next(iter(db.rows))
        if i==0:
            first=db
        if i==1:
            assert first.uid!=db.uid and db.history(k)==[] and db.listing()['items'][0]['status']=='待审'
            assert first.listing()['items'][0]['status']=='通过'
            try:native.apply(db,k,first_payload);raise AssertionError('cross-project accepted')
            except ValueError as e:assert '数据集' in str(e)
            assert native.apply(db,k,dict(first_payload,dataset=db.uid))['proof']!=native.apply(first,k,first_payload)['proof']
        payload=check(db)
        if i==0:
            first_payload=payload
            first.status(k,'通过')
        if dual:
            original=dataset.replace
            snap=db.snapshot(k)
            def fail(path,blob):
                if path==snap['paths'][1] and blob!=snap['blobs'][1]:raise OSError('fail')
                original(path,blob)
            with patch.object(dataset,'replace',fail):
                try:checked(db,k,payload);raise AssertionError('fault missing')
                except OSError:pass
            assert snap['blobs']==db.snapshot(k)['blobs']
        print('PASS',i,db.kind,mode,[c['value'] for c in db.classes])
    catalog.remember(first.uid)
    restarted=projects.Catalog(state)
    assert restarted.recent()[0]['uid']==first.uid
    assert restarted.index(first.uid)['items'][0]['status']=='通过'
    assert len(restarted.open(first.uid).history(k))==2
    pick.append('')
    assert catalog.pick() is None
    pick.append(str(root))
    try:catalog.pick();raise AssertionError('invalid accepted')
    except ValueError:pass
    print('PASS isolated IDs, cross-write rejection, palette, backup, rollback, restart and cancelled selection')

    # Exercise the actual authenticated HTTP endpoints with a simulated native
    # picker. Nothing here points at the running Figma session or a real dataset.
    import socket,threading,time,urllib.request as http,urllib.error,json
    server.catalog=catalog
    projects.register(server.app,catalog)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
        runtime=server.uvicorn.Server(server.uvicorn.Config(server.app,access_log=False,log_config=None))
        thread=threading.Thread(target=runtime.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if runtime.started:break
                time.sleep(.03)
            assert runtime.started
            opener=http.build_opener(http.ProxyHandler({}))
            def request(path,body=None):
                req=http.Request('http://127.0.0.1:'+str(port)+'/datasets'+path,
                    data=None if body is None else json.dumps(body).encode(),
                    headers={'X-Crack-Key':server.secret,'Content-Type':'application/json'})
                with opener.open(req,timeout=10) as response:
                    if '/image/' in path:return response.read()
                    return json.load(response)
            pick.extend(str(root/str(i)/'相同目录名') for i in (0,1))
            one,two=['/'+request('/pick',{})['uid'] for _ in range(2)]
            assert one!=two
            assert request(one+'/image/'+k)==first.image(k).read_bytes()
            assert request(one+'/native/'+k)['dataset']==first.uid
            request(one+'/active',{})
            request(one+'/visited/'+k,{})
            assert request(one+'/index')['last']==k
            result=request(one+'/native/'+k,first_payload)
            commit=dict(first_payload,commit=True,proof=result['proof'])
            try:request(two+'/native/'+k,commit);raise AssertionError('wrong destination')
            except urllib.error.HTTPError as e:assert e.code==409
            assert request(one+'/native/'+k,commit)['plus']==4
            assert request(two+'/index')['items'][0]['status']=='待审'
            assert request(one+'/index')['items'][0]['status']=='已修改'
            print('PASS HTTP folder selection, switching, isolated commits and progress')
        finally:
            runtime.should_exit=True
            thread.join(5)
