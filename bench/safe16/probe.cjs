const {chromium}=require('./runtime/node_modules/playwright-core')
const fs=require('node:fs')
const models=require('./models.json')
const sites=[
 ['ozon.by','/search/?text=','a[href*="/product/"]'],
 ['www.wildberries.by','/catalog/0/search.aspx?search=','a[href*="/catalog/"][href*="/detail.aspx"]']
]
async function probe(browser,[host,path,selector]){
 const page=await browser.newPage({locale:'ru-BY'})
 let current
 page.on('response',r=>{if(current&&r.request().isNavigationRequest())current.history.push(r.status())})
 page.on('requestfailed',r=>{if(current&&r.isNavigationRequest())current.failure=r.failure()?.errorText?.slice(0,70)})
 let paused=false, results=[]
 for(const query of Object.keys(models)){
   const url='https://'+host+path+encodeURIComponent(query)
   const row=current={history:[],query,url,status:'paused'}
   results.push(row)
   if(paused)continue
   try{
     const response=await page.goto(url,{waitUntil:'commit',timeout:7500})
     row.http=response?.status()
     await page.waitForTimeout(3500)
     row.title=(await page.title()).slice(0,120)
     row.domain=new URL(page.url()).hostname
     row.links=await page.locator(selector+':visible').count()
     const body=await page.locator('body').innerText({timeout:4000})
     const blocked=[403,429,498].includes(row.http)||/проверка браузера|капч|captcha|доступ ограничен|подтвердите, что вы|access denied|проверяем ваш браузер|робот|проверка безопасности/i.test(row.title+' '+body.slice(0,500))
     row.status=blocked?'blocked':row.http===200&&row.domain===host&&row.links?'cards':'unverified'
     if(row.status==='cards'){
       row.ld=await page.locator('script[type="application/ld+json"]').allTextContents()
       row.examples=await page.locator(selector+':visible').evaluateAll(nodes=>nodes.slice(0,3).map(a=>[a.pathname,a.innerText.slice(0,120)]))
     }
     paused=blocked||row.http===503
   }catch(e){row.status='error';row.error=e.name;paused=row.history.some(code=>[403,429,498,503].includes(code))}
   console.log(host,query,row.http,row.title,row.status,row.links)
   fs.writeFileSync(__dirname+'/'+host+'.json',JSON.stringify(results,null,2))
   if(!paused)await page.waitForTimeout(2500)
 }
 fs.writeFileSync(__dirname+'/'+host+'.json',JSON.stringify(results,null,2))
 await page.context().close({reason:'done'})
}
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.LOCALAPPDATA+'/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe'})
 try{await Promise.all(sites.map(site=>probe(browser,site)))}finally{await browser.close()}
})()
