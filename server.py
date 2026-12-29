import sys,secrets
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'vendor'))
from fastapi import FastAPI,Request
from fastapi.responses import Response,JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn
from projects import Catalog,register

keyfile=ROOT/'local.key'
secret=keyfile.read_text().strip()
if len(secret)!=64:raise RuntimeError('请检查 local.key 并重新执行 node build.cjs')
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
catalog=None

@app.middleware('http')
async def guard(req:Request,call):
    if catalog is not None and req.url.path not in ('/health','/datasets') and not req.url.path.startswith('/datasets/'):
        return JSONResponse({'detail':'请关闭并重新运行 Figma 中的新版插件'},409)
    if req.url.path!='/health':
        if not secrets.compare_digest(req.headers.get('x-crack-key',''),secret):return Response(status_code=403)
    if req.method=='POST' and not 0<=int(req.headers.get('content-length','-1'))<=16000000:return Response(status_code=413)
    res=await call(req)
    res.headers['Cache-Control']='no-store'
    res.headers['X-Frame-Options']='DENY'
    return res
app.add_middleware(CORSMiddleware,allow_origins=['*'],allow_methods=['GET','POST'],allow_headers=['X-Crack-Key','Content-Type'],expose_headers=['X-Count'])
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1'])

@app.exception_handler(ValueError)
async def invalid(req,err):return JSONResponse({'detail':str(err)},409)

@app.get('/health')
def health():return {'app':'CrackRefine','demo':False}

def prepare():
    import msvcrt
    global lock,catalog
    path=ROOT/'state'
    path.mkdir(exist_ok=True)
    lock=(path/'service.lock').open('a+b')
    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:raise RuntimeError('MaskRefine 已在运行')
    catalog=Catalog(ROOT)
    register(app,catalog)
    return catalog
