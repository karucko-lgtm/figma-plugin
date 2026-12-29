import sys, csv, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'vendor'))
import dataset as d
import numpy as np

def copy_samples(dest):
    dest.mkdir(exist_ok=True)
    # Build a complete, disposable SAM-style dataset without reading user images.
    for name in ('images','masks','masks_class','instances'):
        (dest/name).mkdir()
    rows=[]
    for i,(w,h) in enumerate(((100,80),(155,105),(240,180))):
        k=f'sample-{i}'
        row=dict(image_id=k,image_path=f'images/{k}.png',mask_path=f'masks/{k}_mask_line.png',
                 mask_class_path=f'masks_class/{k}_mask_class.png',instances_path=f'instances/{k}.json',
                 width=w,height=h,split='train',n_longitudinal=1,n_transverse=1,n_instances=2,
                 has_crack=1,is_empty_mask=0)
        mask=np.zeros((h,w),np.uint8)
        mask[30:h-8,35:40]=1
        mask[35:38,50:w-5]=2
        meta=d.rebuild(dict(image_id=k,width=w,height=h,instances=[]),mask,mask)
        row.update(n_mask_pixels=int(np.count_nonzero(mask)),mask_ratio=float(np.mean(mask>0)))
        (dest/row['image_path']).write_bytes(d.encode(np.zeros((h,w,3),np.uint8)))
        (dest/row['mask_path']).write_bytes(d.encode((mask>0).astype(np.uint8)*255))
        (dest/row['mask_class_path']).write_bytes(d.encode(mask))
        (dest/row['instances_path']).write_bytes(d.pack(meta))
        rows.append(row)
    with (dest/'manifest.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

def test():
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        base=Path(tmp)/'samples'
        copy_samples(base)
        db=d.Dataset(base,Path(tmp)/'progress')
        for k in db.rows:
            s=db.snapshot(k)
            a=s['mask'].copy()
            a[0:14,0:14]=1;a[3:9,3:9]=0;a[18,18]=2
            a[20:25,20:25]=2
            y,x=np.argwhere(s['mask']>0)[0]
            a[y,x]=0
            t=time.time()
            rev=db.save(k,s['rev'],a.tobytes())
            now=db.snapshot(k)
            assert np.array_equal(now['mask'],a) and now['rev']==rev
            assert int(now['row']['n_mask_pixels'])==np.count_nonzero(a)
            print(k,len(s['meta']['instances']),len(now['meta']['instances']),round(time.time()-t,2),flush=True)
            try:db.save(k,s['rev'],a.tobytes());raise AssertionError
            except ValueError:pass
            db.restore(k,db.history(k)[0],rev)
            assert db.snapshot(k)['blobs']==s['blobs']
        original=d.replace
        def fault(path,b):
            if path==s['paths'][2] and b!=s['blobs'][2]: raise OSError('test fault')
            original(path,b)
        d.replace=fault
        try:db.save(k,s['rev'],a.tobytes());raise AssertionError
        except OSError:pass
        finally:d.replace=original
        assert db.snapshot(k)['blobs']==s['blobs']
        import models
        class Fixture:
            def predict(self,rgb,mask,points,category):
                mask[0,0]=category
                return mask
        provider=Fixture()
        sample=np.zeros((3,3),dtype=np.uint8)
        out=models.propose(provider,np.zeros((3,3,3),dtype=np.uint8),sample,[],2)
        assert out[0,0]==2 and sample[0,0]==0 and not models.providers()
        keys=list(db.rows)[:2]
        snapshots=[db.snapshot(key) for key in keys]
        for key,snapshot in zip(keys,snapshots):
            changed=snapshot['mask'].copy()
            changed[1,1]=2-int(changed[1,1]==2)
            db.save(key,snapshot['rev'],changed.tobytes())
        other=db.snapshot(keys[1])['rev']
        db.restore(keys[0],db.history(keys[0])[0],db.snapshot(keys[0])['rev'])
        assert db.snapshot(keys[1])['rev']==other
        print('PASS: detachable adapter, independent row rollback')
        print('PASS: paired PNG, pixels, instances, manifest, stale write, recovery')
if __name__=='__main__':
    test()
