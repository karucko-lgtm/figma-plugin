// Regression test for fractional screen coordinates on scaled Windows desktops.
const assert=require('node:assert/strict')
const vm=require('node:vm'),fs=require('node:fs')
const sizes=[],errors=[]
const check=(out,x,y)=>{assert(Number.isInteger(x)&&Number.isInteger(y));out.push([x,y])}
const ui={
  resize:(w,h)=>check(sizes,w,h),
  postMessage:m=>errors.push(m)
}
let initial
const figma={showUI(html,options){initial=options},on(){},ui}
vm.runInNewContext(fs.readFileSync(__dirname+'/plugin/code.js','utf8'),{figma,__html__:''})
assert.equal(initial.title,'MaskRefine')
assert.deepEqual([initial.width,initial.height],[332,620])
const resize=(w,h)=>ui.onmessage({op:'resize',w,h})
for(let i=0;i<500;i++)resize(1180-i/1.75,740-i/1.75)
assert.equal(sizes.length,500)
for(const invalid of [null,'700',NaN,Infinity,undefined]){
  resize(invalid,500)
  resize(500,invalid)
}
assert.equal(sizes.length,500)
resize(1000.1,609.6)
resize(312,50)
resize(-80.1,500.3)
resize(1463,914)
assert.deepEqual(sizes.slice(-4),[[1000,610],[312,380],[290,500],[1463,914]])
assert.deepEqual(errors,[])
console.log('PASS: native panel dimensions, fractional resize, invalid values and minimum size')
