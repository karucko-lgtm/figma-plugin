"""Native adapter regression tests. All writes are to TemporaryDirectory copies."""
import tempfile,base64,io
from pathlib import Path
import verify
import dataset as d
import native_masks as n
import numpy as np
from PIL import Image

def pixels(layer):
    x,y,w,h=layer['box']
    a=np.zeros((h,w),dtype=np.uint8)
    area=0
    for path in layer['path'].split(' Z'):
        tokens=path.split()
        if not tokens:continue
        pts=[(int(tokens[i+1]),int(tokens[i+2])) for i in range(0,len(tokens),3)]
        for (u,v),(s,t) in zip(pts,pts[1:]+pts[:1]):
            assert u==s or v==t
            area+=u*(t-v)
            if u==s:a[min(t,v):max(t,v),u:]^=1
    assert area==int(a.sum())
    return a

def png(a):
    rgba=np.zeros(a.shape+(4,),dtype=np.uint8)
    rgba[:,:,3]=a*255
    f=io.BytesIO()
    Image.fromarray(rgba).save(f,format='PNG')
    return base64.b64encode(f.getvalue()).decode()

def checked(db,k,req):
    r=n.apply(db,k,req)
    return n.apply(db,k,{**req,'proof':r['proof'],'commit':True})

def verify_native():
    rng=np.random.default_rng(123)
    for _ in range(80):
        a=rng.integers(0,2,(16,22),dtype=np.uint8)
        a[0,0]=a[-1,-1]=1
        yy,xx=np.where(a)
        geometry=d.instance_geometry({},xx,yy)
        assert np.array_equal(a,pixels(dict(box=geometry['bbox'],path=n.outline(geometry))))
    print('PASS: integer edges on 80 sparse masks with holes and diagonal contacts')
    with tempfile.TemporaryDirectory(dir=verify.ROOT) as folder:
        p=Path(folder)
        verify.copy_samples(p/'copy')
        db=d.Dataset(p/'copy',p/'progress')
        for k in db.rows:
            orig=db.snapshot(k)
            desc=n.describe(db,k)
            layers=[]
            for a in desc['layers']:
                x,y,_,_=a['box']
                layers.append(dict(id=a['id'],cat=a['cat'],x=x,y=y,png=png(pixels(a))))
            req=dict(rev=desc['rev'],imageDigest=desc['imageDigest'],layers=layers)
            result=checked(db,k,req)
            assert not any(result[f] for f in ['plus','minus','flip','changed','deleted'])
            assert db.snapshot(k)['blobs']==orig['blobs']
            print('PASS: exact vector raster roundtrip',k,len(layers))
        layers=[dict(id=a['id'],cat=a['cat']) for a in desc['layers']]
        req.update(layers=layers)
        removed=layers.pop()['id']
        added=np.ones((14,16),dtype=np.uint8)
        added[3:9,2:5]=0
        layers.extend([dict(id=None,cat=1,x=6,y=6,png=png(added)),
                       dict(id=None,cat=2,x=12,y=12,png=png(added))])
        try:n.apply(db,k,dict(req,commit=True,proof='wrong'));raise AssertionError
        except ValueError:pass
        r=checked(db,k,req)
        assert removed not in r['ids'] and r['deleted']==1 and r['changed']==2
        now=db.snapshot(k)
        assert now['mask'][12,12]==2
        d.verify_instances(now['meta'],now['mask'])
        assert int(now['row']['n_instances'])==len(layers)
        assert int(now['row']['n_mask_pixels'])==np.count_nonzero(now['mask'])
        try:checked(db,k,req);raise AssertionError
        except ValueError:pass
        db.restore(k,db.history(k)[0],r['rev'])
        assert db.snapshot(k)['blobs']==orig['blobs']
        print('PASS: instance identity, overlaps, version, backup and restore')

if __name__=='__main__':verify_native()
