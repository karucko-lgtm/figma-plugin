const fs=require('fs'),esbuild=require('esbuild'),crypto=require('crypto');
if(!fs.existsSync('local.key')) fs.writeFileSync('local.key',crypto.randomBytes(32).toString('hex'));
const domains=require('./plugin/manifest.json').networkAccess.devAllowedDomains
if(domains.length!==1||domains[0]!=='http://localhost:17653')
  throw new Error('Figma development origin must be http://localhost:17653')
const code=esbuild.buildSync({entryPoints:['native.js'],bundle:true,write:false,target:'es2017',charset:'utf8'}).outputFiles[0].text
const panel=esbuild.buildSync({entryPoints:['panel.js'],bundle:true,write:false,target:'chrome108',charset:'utf8',
  define:{LOCAL_API:JSON.stringify(domains[0]),LOCAL_KEY:JSON.stringify(fs.readFileSync('local.key','utf8').trim())}
}).outputFiles[0].text
const out=process.argv.includes('--preview')?'preview-build':'plugin'
fs.mkdirSync(out,{recursive:true})
const icons=require('lucide-react'),react=require('react')
const {renderToStaticMarkup}=require('react-dom/server')
const html=fs.readFileSync('panel.html','utf8')
  .replace('/*STYLE*/',()=>fs.readFileSync('panel.css','utf8'))
  .replace(/<i data-icon="(\w+)"><\/i>/g,(_,name)=>renderToStaticMarkup(
    react.createElement(icons[name],{size:16,strokeWidth:1.65})))
  .replace('/*BUNDLE*/',()=>panel)
fs.writeFileSync(out+'/code.js',code)
fs.writeFileSync(out+'/ui.html',html)
