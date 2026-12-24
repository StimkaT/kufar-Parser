const assert=require('node:assert/strict')
const fs=require('node:fs')
const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const dom=new JSDOM(fs.readFileSync('index.html','utf8'),{url:'http://localhost',runScripts:'outside-only'})
const w=dom.window,d=w.document
w.fetch=async()=>({ok:false})
w.eval(fs.readFileSync('analytics.js','utf8').replace('return {attach,mark,closed,decorate,sync};',
 'return {attach,mark,closed,decorate,sync,set(items){summaries=items}};')+'\nwindow.a=lotAnalytics')
const grid=d.querySelector('#grid')
grid.innerHTML='<article class="card" data-id="1"><img><button>Обновить</button></article>'
const card=grid.firstChild
card.catalogAd={ad_id:'1'}
const verify=(c,v)=>{
 assert.equal(c.classList.contains('lot-withdrawn'),v)
 assert.equal(c.querySelectorAll('.lot-off-label').length,Number(v))
}
for(const status of ['error','missing','sold','removed','expired','absent','active']){
 w.a.set({1:{status,checked:20}})
 w.a.decorate(card)
 w.a.decorate(card)
 verify(card,['sold','removed','expired','absent'].includes(status))
 assert.equal(card.querySelector('button').disabled,false)
}
w.a.set({1:{known:'removed',checked:20}})
w.a.sync({activeLikedAt:{1:30}})
verify(card,false)
w.a.set({})
const r=d.createElement('article')
r.dataset.row='1'
r.innerHTML='<div class="visual"><button></button></div>'
d.querySelector('#radar').append(r)
for(const v of [true,false]){
 w.a.sync({withdrawnAt:v?{1:20}:{}})
 verify(card,v)
 verify(r,v)
 if(v)assert.equal(w.getComputedStyle(card).opacity,'0.5')
}
for(const withdrawn of [true,false]){
 card.catalogAd.market={withdrawn}
 w.a.decorate(card)
 verify(card,withdrawn)
}
w.grid=grid
w.renderedKey='previous'
w.profile='mkt_a'
let requests=0
w.refresh=(more,user)=>{assert.equal(more,false);assert.equal(user,true);requests++}
w.eval(fs.readFileSync('analytics.js','utf8')+'\nwindow.market=marketUI')
const market=w.market
market.show(w.profile)
const period=d.getElementById('sale-period'), duration=d.getElementById('sale-duration')
const tab=i=>d.querySelector('[data-market-tab="'+i+'"]')
assert.equal(period.hidden,true)
tab(9).click()
assert.equal(period.hidden,false)
assert.equal(duration.value,'0')
assert.equal(duration.options.length,6)
for(const i of [1,2,3,4,5,0,2]){
 duration.value=String(i)
 duration.dispatchEvent(new w.Event('change'))
 assert.equal(market.salePeriod,i)
 assert.equal(grid.children.length,0)
}
assert.equal(requests,8)
market.update({counts:[15,0,0,0,0,0,0],withdrawn:10,withdrawn_found:0})
assert.equal(tab(9).querySelector('b').textContent,'(0)')
tab(0).click()
assert.equal(period.hidden,true)
tab(9).click()
assert.equal(market.salePeriod,0)
market.show('mkt_b')
assert.equal(period.hidden,true)
w.close()
console.log('Withdrawn OK')
