import {parseHTML} from 'linkedom'
import robotsParser from 'robots-parser'

const files=FRESH_FILES
const memo=new Map(), visitors=new Map(), backoff=new Map()
const agent='JobFreshnessValidator'
const sample=[
 ['Northstar','Product Designer','Greenhouse',200,'<button>Apply now</button>'],
 ['Forma','Frontend Engineer','Lever',200,'<p>Applications closed</p>'],
 ['Lumen','Data Analyst','Web',403,''],
 ['Relay','Platform Engineer','Lever',200,'<button>Apply</button>'],
 ['Arcwell','UX Researcher','Web',410,''],
 ['Cascade','Product Manager','Greenhouse',200,'<button>Submit application</button>']
]
function identify(raw){
  let u
  try{u=new URL(raw)}catch{return}
  if(u.protocol!=='https:'||u.username||u.password||u.port)return
  const path=u.pathname.replace(/\/$/,'')
  let m
  if(u.hostname==='jobs.ashbyhq.com' && (m=path.match(/^\/([\w-]+)\/([a-f0-9-]{36})(?:\/application)?$/i)))
    return ['Ashby',u.origin+'/'+m[1]+'/'+m[2]+'/application',m[2]]
  if(u.hostname==='jobs.smartrecruiters.com' && (m=path.match(/^\/([\w-]+)\/(\d+)(?:-[^/]*)?$/)))
    return ['SmartRecruiters',u.origin+path,m[2]]
  if(u.hostname==='stripe.com' && (path==='/jobs/search'||/^\/careers\/listing\/[\w-]+\/\d+$/.test(path))){
    const id=path==='/jobs/search'?u.searchParams.get('gh_jid'):path.split('/').pop()
    if(/^\d+$/.test(id)&&u.searchParams.getAll('gh_jid').every(s=>s===id))
      return ['Greenhouse','https://boards-api.greenhouse.io/v1/boards/stripe/jobs/'+id+'?questions=true',id]
  }
  if(u.hostname==='unstop.com' && (m=path.match(/^\/(jobs|internships)\/([a-z0-9_-]+-\d+)(?:\/amp)?$/i)))
    return ['Unstop',u.origin+'/'+m[1]+'/'+m[2]+'/amp']
  if(['boards.greenhouse.io','job-boards.greenhouse.io'].includes(u.hostname) && (m=path.match(/^\/([\w-]+)\/jobs\/(\d+)$/)))
    return ['Greenhouse','https://boards-api.greenhouse.io/v1/boards/'+m[1]+'/jobs/'+m[2]+'?questions=true',m[2]]
  if(u.hostname==='jobs.lever.co' && (m=path.match(/^\/([\w-]+)\/([a-f0-9-]{36})(?:\/apply)?$/i)))
    return ['Lever','https://api.lever.co/v0/postings/'+m[1]+'/'+m[2]+'?mode=json',m[2]]
}
async function read(response,limit){
  let count=0, out=''
  const decoder=new TextDecoder()
  for await(const part of response.body){
    count+=part.byteLength
    if(count>limit)throw Error('Too large')
    out+=decoder.decode(part,{stream:true})
  }
  return out+decoder.decode()
}
const unknown=reason=>({status:'Unverified',reason})
function classify(code,html,source,url,id){
  const {document}=parseHTML(/<html[\s>]/i.test(html)?html:'<html><body>'+html+'</body></html>')
  const scripts=[...document.querySelectorAll('script')]
  const jobs=scripts.filter(s=>s.getAttribute('type')==='application/ld+json').flatMap(el=>{
    try{const v=JSON.parse(el.textContent);return [v].flat().flatMap(o=>o['@graph']||o).filter(o=>o['@type']==='JobPosting')}catch{return []}
  })
  const state=source==='Ashby' && scripts.find(t=>t.textContent.trim().startsWith('window.__appData = '))?.textContent
  document.querySelectorAll('script,style,template,nav,aside,footer,[hidden],[aria-hidden=true],noscript').forEach(e=>e.remove())
  const root=document.querySelector('main')||document.body
  const text=document.documentElement?.textContent||''
  if([401,403,406,429,451].includes(code)||/captcha|access denied|verify you are human|just a moment|too many requests|temporarily unavailable|security check|request blocked/i.test(text))
    return unknown('Source restricted access or could not serve the page.')
  if([404,410].includes(code))return {status:'Expired',reason:'Listing unavailable (HTTP '+code+').'}
  if(code!==200)return unknown('Source unavailable.')
  const headings=[...root.querySelectorAll('h1')].filter(h=>h.textContent.trim())
  if(headings.length>1||jobs.length>1)return unknown('Multiple possible listings.')
  const job=jobs[0]||{}
  const fullTitle=(job.title||headings[0]?.textContent||'').trim()
  const title=fullTitle.slice(0,160)
  let published=false,company=job.hiringOrganization?.name,deadline=job.validThrough
  if(source==='Ashby'){
    if(!state)return unknown('Missing published posting data.')
    const data=JSON.parse(state.trim().slice('window.__appData = '.length).split(/;\s*(?:\/\/|$)/,1)[0])
    const post=data.posting
    if(post?.id!==id||data.organization?.hostedJobsPageSlug!==new URL(url).pathname.split('/')[1]||
       typeof post.title!=='string'||!fullTitle||post.title.trim()!==fullTitle||
       data.maintenanceMode||post.isConfidential!==false)return unknown('Incomplete posting identity.')
    published=post.isListed===true
    company=data.organization.name
    deadline=post.applicationDeadline||deadline
  }
  if(source==='SmartRecruiters'){
    if(document.querySelector('link[rel=canonical]')?.getAttribute('href')?.replace(/\/$/,'')!==url||
       !document.querySelector('h1[itemprop=title]'))return unknown('No matching canonical job.')
    company=document.querySelector('[itemprop=hiringOrganization] [itemprop=name]')?.getAttribute('content')
    published=!!document.querySelector('.js-oneclick[data-sr-track=apply]:not([disabled]):not(.hidden):not([aria-disabled=true])')
  }
  const closed=[...root.querySelectorAll('span,h1,h2,p,button,[role=alert]')].find(e=>/^(?:(?:free )?registration closed|applications (?:are )?closed|(?:this )?(?:job|position|opportunity) (?:is no longer available|has expired|has been filled|is closed)|(?:404[ -]*)?page not found|404 not found)[.!]?$/i.test(e.textContent.trim()))
  const open=[...root.querySelectorAll('a[href]:not([href="#"]),button')].some(e=>!e.disabled&&!e.hasAttribute('disabled')&&e.getAttribute('aria-disabled')!=='true'&&/^(apply( now)?|register now|submit application)$/i.test(e.textContent.trim()))
  const date=Date.parse(deadline)
  const past=date<Date.now()-(/Z$|[+-]\d\d:\d\d$/.test(deadline)?0:43200000)
  if(((closed||past)&&(open||published))||(closed&&date>Date.now()))return {title,...unknown('Conflicting or ambiguous listing evidence.')}
  if(published&&title)return {title,company,status:'Active',reason:source==='Ashby'?'Matching published posting on application route.':'Canonical job with enabled application control.'}
  if(closed||past)return {title,status:'Expired',reason:closed?.textContent.trim()||'Application deadline passed.'}
  if(title&&open)return {title,status:'Active',reason:'Listing has an application control.'}
  return {title,...unknown('Insufficient public evidence.')}
}
async function request(url){
  const host=new URL(url).host
  if(backoff.get(host)>Date.now())throw Error()
  const res=await fetch(url,{redirect:'manual',headers:{'User-Agent':agent+'/1.0'},signal:AbortSignal.timeout(10000)})
  if([429,503].includes(res.status)){
    const val=res.headers.get('retry-after')
    backoff.set(host,Math.max(Date.now()+60000,Date.parse(val)||0,Date.now()+(Number(val)||3600)*1000))
  }
  return res
}
const rules=new Map()
const pacing=new Map()
async function permitted(url,evidence){
  const robots=new URL('/robots.txt',url).href
  let policy=rules.get(robots)
  if(!policy||policy.until<Date.now()){
    const r=await request(robots)
    evidence.push('robots.txt HTTP '+r.status)
    if(![200,404,410].includes(r.status)){
      rules.set(robots,{denied:r.status,until:Date.now()+300000})
      return false
    }
    const body=r.ok?await read(r,250000):''
    if(/<html/i.test(body))return false
    policy={parser:robotsParser(robots,body),empty:!body.trim(),until:Date.now()+600000}
    rules.set(robots,policy)
  }
  if(policy.denied){evidence.push('robots.txt HTTP '+policy.denied+' (cached)');return false}
  const delay=policy.parser.getCrawlDelay(agent)||0
  const allowed=policy.parser.isAllowed(url,agent)
  if(allowed===false||delay>5)return false
  if(delay){
    const at=Math.max(pacing.get(robots)||0,Date.now()+delay*1000)
    pacing.set(robots,at+delay*1000)
    await new Promise(resolve=>setTimeout(resolve,at-Date.now()))
    evidence.push('Crawl delay respected · '+delay+'s')
  }
  return allowed===true||policy.empty
}
async function inspect([source,url,id],evidence,raw){
  if(!await permitted(url,evidence))return unknown('Source policy could not be confirmed.')
  if(source==='Unstop'&&!await permitted(url.replace(/\/amp$/,''),evidence))return unknown('Source policy could not be confirmed.')
  let r
  try{r=await request(url)}
  catch(err){
    if(err.name!=='TimeoutError'||source!=='Lever')throw err
    evidence.push('Public ATS timed out · one paced retry')
    if(!await permitted(url,evidence))return unknown('API policy could not be confirmed.')
    r=await request(url)
  }
  evidence.push('HTTP '+r.status)
  if(source==='Ashby'&&[404,410].includes(r.status)&&!new URL(raw).pathname.replace(/\/$/,'').endsWith('/application')){
    const direct=url.slice(0,-'/application'.length)
    const app=classify(r.status,await read(r,2000000),source,url,id)
    if(app.status!=='Expired'||!await permitted(direct,evidence))return unknown('Application unavailable without direct confirmation.')
    const posting=await request(direct)
    evidence.push('Direct posting HTTP '+posting.status)
    if([404,410].includes(posting.status)){
      const body=await read(posting,2000000)
      const result=classify(posting.status,body,source,direct,id)
      if(result.status==='Expired'&&body.includes('window.__appData')&&!/"isListed"\s*:\s*true/.test(body))
        return {status:'Expired',reason:'Publisher returned missing job and application pages.',final_url:direct,method:'Application + direct posting'}
    }
    return unknown('Application missing without matching direct posting evidence.')
  }
  if(source==='Greenhouse'&&r.status===404&&new URL(raw).hostname==='job-boards.greenhouse.io'){
    const board=new URL(url).pathname.split('/')[3]
    const direct='https://job-boards.greenhouse.io/'+board+'/jobs/'+id
    const feed='https://boards-api.greenhouse.io/v1/boards/'+board+'/jobs'
    if(!await permitted(direct,evidence)||!await permitted(feed,evidence))return unknown('Board policy could not be confirmed.')
    const page=await request(direct)
    const expected='https://job-boards.greenhouse.io/'+board+'?error=true'
    evidence.push('Direct posting HTTP '+page.status)
    if(![301,302,303,307,308].includes(page.status)||!page.headers.get('location')||
        new URL(page.headers.get('location'),direct).href!==expected)return unknown('No explicit board error redirect.')
    evidence.push('Employer board redirected the job with error=true')
    const index=await request(feed)
    evidence.push('Official board HTTP '+index.status)
    if(index.ok){
      const {jobs,meta}=JSON.parse(await read(index,2000000))
      if(Array.isArray(jobs)&&jobs.length&&meta?.total===jobs.length&&jobs.every(j=>j.id&&String(j.id)!==id)){
        evidence.push('ID '+id+' absent from all '+jobs.length+' published jobs')
        return {status:'Expired',reason:'Job unavailable on its board and individual API.',method:'Public ATS + direct posting',final_url:direct}
      }
    }
    return unknown('No complete independent board confirmation.')
  }
  if(['Unstop','Ashby','SmartRecruiters'].includes(source)){
    if([404,410].includes(r.status)&&new URL(raw).pathname.replace(/\/$/,'')!==new URL(url).pathname)
      return unknown('Alternate representation unavailable.')
    if(id)evidence.push('Posting ID '+id)
    return classify(r.status,[200,404,410].includes(r.status)?await read(r,2000000):'<html><body></body></html>',source,url,id)
  }
  if(source==='Lever'&&[404,410].includes(r.status)){
    const direct=new URL(raw)
    if(direct.pathname.replace(/\/$/,'').endsWith('/apply'))return unknown('No confirmed public ATS record.')
    direct.search='';direct.hash=''
    if(!await permitted(direct.href,evidence))return unknown('Listing policy could not be confirmed.')
    const listing=await request(direct.href)
    evidence.push('Direct posting HTTP '+listing.status)
    if([404,410].includes(listing.status)){
      const html=await read(listing,1000000)
      const {document}=parseHTML('<html><body>'+html+'</body></html>')
      document.querySelectorAll('script,style,template,nav,footer,[hidden]').forEach(el=>el.remove())
      const content=document.documentElement.textContent.replace(/\s+/g,' ')
      if(/job posting you.re looking for might have closed|job (posting )?is no longer available/i.test(content)&&
         !/access denied|captcha|verify you are human|just a moment|request blocked/i.test(content))
        return {status:'Expired',reason:'Posting unavailable on both Lever and its public API.',method:'Public ATS + direct posting',final_url:direct.href}
    }
    return unknown('Missing ATS record without direct closure confirmation.')
  }
  if(!r.ok)return unknown('No confirmed public ATS record.')
  const data=JSON.parse(await read(r,1000000))
  const link=data.absolute_url||data.applyUrl
  if(String(data.id)!==id||identify(link)?.[1]!==url)return unknown('ATS identity could not be verified.')
  const title=String(data.title||data.text||'').slice(0,160)
  evidence.push('Posting ID '+id)
  if(data.application_deadline && Date.parse(data.application_deadline)<Date.now())return unknown('Past application deadline on published posting.')
  if(title&&(source==='Greenhouse'?data.questions?.length:/\/apply\/?$/.test(link)))
    return {title,status:'Active',reason:'Matching ATS posting and application path.'}
  return {title,...unknown('No confirmed application path.')}
}
async function check(raw,refresh,retry,demo){
  const start=Date.now(), evidence=[]
  const info=identify(raw)
  const [company,title,provider,code,content]=sample[demo]||[]
  const source=provider||info?.[0]||'Unsupported'
  let method=provider?'Simulated':!info?'Source policy':source==='Ashby'?'Application destination':['Greenhouse','Lever'].includes(source)?'Public ATS':'HTTP'
  const key=info && info[1]+'|'+new URL(raw).pathname
  if(key&&!refresh&&memo.get(key)?.until>start)return {...memo.get(key).row,url:raw,cached:true}
  let result
  try{
    if(provider){
      evidence.push('HTTP '+code)
      result={...classify(code,'<html><body><h1>'+title+'</h1>'+content+'</body></html>'),company,title,simulated:true}
    }else result=info?await inspect(info,evidence,raw):unknown('No authorized hosted adapter for this URL.')
  }catch(err){result=unknown(err.name==='TimeoutError'?'Source timed out.':err.name==='SyntaxError'?'Unreadable listing metadata.':'Source unavailable or response exceeded limits.')}
  const category=result.status==='Active'?'Confirmed open':result.status==='Expired'?'Confirmed closed':
    /policy|restricted|authorized|timed out|source unavailable/i.test(result.reason)||evidence.some(x=>/^HTTP (401|403|406|429)/.test(x))?'Inaccessible source':'Insufficient or conflicting evidence'
  evidence.push(category)
  const checked_at=new Date().toISOString()
  method=result.method||method
  const row={...result,url:raw,source,method,category,checked_at,final_url:result.final_url||info?.[1]||raw,duration_ms:Date.now()-start,
    evidence:[...evidence,result.reason],attempts:[{checked_at,method,reason:result.reason,evidence}],
    decision:{Active:'Keep',Expired:'Remove',Unverified:'Deprioritize'}[result.status],
    next_check:info&&!retry&&result.status==='Unverified'&&category!=='Inaccessible source'?new Date(Date.now()+300000).toISOString():null}
  if(key){
    if(memo.size>=300)memo.delete(memo.keys().next().value)
    memo.set(key,{row:{...row,url:key},until:Date.now()+(result.status==='Unverified'?30000:300000)})
  }
  return row
}
const headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'none'"}
export default {async fetch(req){
  const u=new URL(req.url),p=u.pathname
  if(req.method==='GET'&&Object.hasOwn(files,p))return new Response(files[p],{headers:{...headers,'Content-Type':(p==='/'?'text/html':p.endsWith('.css')?'text/css':'text/javascript')+'; charset=utf-8'}})
  if(p==='/api/demo'&&req.method==='GET')return Response.json(await Promise.all(sample.map((_,i)=>i).filter(i=>!u.searchParams.has('index')||String(i)===u.searchParams.get('index')).map(i=>check('https://example.org/jobs/'+i,false,false,i))),{headers})
  if(!['/api/validate','/api/latest'].includes(p)||req.method!=='POST')return new Response('Not found',{status:404})
  if(!req.headers.get('content-type')?.startsWith('application/json')||(req.headers.get('origin')&&req.headers.get('origin')!==u.origin))return new Response(null,{status:403})
  let input
  try{input=JSON.parse(await read(req,32000))}catch{return new Response(null,{status:400})}
  if(!Array.isArray(input?.urls)||!input.urls.length||input.urls.length>25||input.urls.some(s=>typeof s!=='string'||s.length>2048))return new Response(null,{status:422})
  const ip=req.headers.get('cf-connecting-ip')||'unknown'
  const now=Date.now()
  if(visitors.size>3000)visitors.clear()
  const limit=visitors.get(ip)
  const item=limit?.until>now?limit:{until:now+60000,count:0}
  item.count+=input.urls.length
  visitors.set(ip,item)
  if(item.count>50)return new Response(null,{status:429})
  const urls=[...new Set(input.urls)],rows=[]
  async function run(){
    while(urls.length){
      const index=urls.length-1
      rows[index]=await check(urls.pop(),input.refresh===true||p==='/api/latest',p==='/api/latest')
    }
  }
  await Promise.all([run(),run(),run()])
  return Response.json(rows,{headers})
}}
