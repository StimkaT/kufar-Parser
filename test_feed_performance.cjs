const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const app = fs.readFileSync('app.js','utf8')
const pending = [], errors = []
const ctx = {
  profile:'a',poll:0,AbortController,document:{body:{classList:{contains:()=>true}},
  querySelector:()=>({set textContent(v){errors.push(v)}})},
  window:{kBusy:{start(){throw Error('overlay on inline cards')},stop(){}}},
  sidebarUI:{feedOptions:()=>({})},speechAlerts:{cursor:()=>''},feedQuery:()=>'',
  fetch:(url,{signal})=>new Promise(resolve=>pending.push({signal,resolve})),
  setInterval:fn=>{ctx.tick=fn},startFeed(){}
}
vm.createContext(ctx)
const from=app.indexOf('let feedRequest')
vm.runInContext(app.slice(from,app.indexOf('\n}',app.indexOf('async function refresh(more',from))+2)+
  '\n'+app.split('\n').find(line=>line.startsWith('startFeed();setInterval')),ctx)
async function run(){
  ctx.tick()
  ctx.tick()
  assert.equal(pending.length,1)
  ctx.profile='b'
  const next=ctx.refresh(false,true)
  assert(pending[0].signal.aborted)
  pending[0].resolve({json(){throw Error('stale response parsed')}})
  await Promise.resolve()
  ctx.tick()
  assert.equal(pending.length,2)
  ctx.poll++
  pending[1].resolve({})
  await next
  ctx.tick()
  assert.equal(pending.length,3)
  ctx.poll++
  pending[2].resolve({})
  await Promise.resolve()
  assert.deepEqual(errors,[])
  console.log('Feed concurrency OK')
}
run().catch(e=>{console.error(e);process.exitCode=1})
