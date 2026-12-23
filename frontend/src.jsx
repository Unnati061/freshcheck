import React, {useState, useRef, useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import Papa from 'papaparse'
import {Layers, CircleCheck, CircleX, CircleHelp, Link2, Upload, ArrowRight, ChevronDown, ListChecks, Columns2, FlaskConical, LoaderCircle, ListFilter, CheckCheck} from 'lucide-react'
import './style.css'

const states = ['All','Active','Expired','Unverified']
const icons = [Layers,CircleCheck,CircleX,CircleHelp]
const clean = text => [...new Set(text.split(/\r?\n/).map(x=>x.trim()).filter(Boolean))]
const name = r => r.title || r.url
function Badge({status}){
  return <span className={'badge '+status}>{status}</span>
}

function Row({r,recheck,busy,snapshot}){
  const [open,toggle] = useState(false)
  const date = new Date(r.checked_at)
  return <><tr className="job" onClick={()=>toggle(!open)}>
    <td><div className="flex items-center gap-3">
      <span className={'logo '+r.source}>{(r.company || r.source).slice(0,1)}</span>
      <div className="min-w-0"><b className="block truncate" title={r.url}>{name(r)}</b>
      <small className="block truncate">{r.company ? r.company+' · ':''}{r.source==='Generic'?'Web':r.source}</small></div></div></td>
    <td><Badge status={r.status}/>{r.status==='Unverified' && <button className="upload mt-1" disabled={busy} onClick={e=>{e.stopPropagation();recheck(r)}}>Revalidate</button>}</td>
    <td>{r.reason}<small className="block">{r.method} · {r.decision}</small></td>
    <td title={date.toLocaleString()}>{date.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'})}{r.cached?' · Cached':''}</td>
    <td><button aria-label={'Details for '+name(r)} aria-expanded={open}><ChevronDown size={17} className={open?'rotate-180':''}/></button></td>
  </tr>
  {open && <tr><td colSpan="5" className="details">
    <strong>{r.decision} · {r.reason}</strong>
    <p>{[...new Set(r.evidence)].join('  /  ')}</p>
    <p>Submitted URL · {r.url}</p><p>Final URL · {r.final_url || 'Unavailable'}</p>
    <p>{date.toLocaleString()} · {r.duration_ms} ms · {r.simulated?'Simulated':r.snapshot?'Saved HTML':r.cached?'Cached result':'Live check'}</p>
    {snapshot && r.status==='Unverified' && ['Indeed','Naukri','Instahyre'].includes(r.source) &&
      <label onClick={e=>e.stopPropagation()}>Check a job description saved within the last 15 minutes (HTML, up to 2 MB). Only use public pages without personal data.
        <input type="file" accept=".htm,.html" disabled={busy} onChange={e=>{const file=e.target.files[0];e.target.value='';if(file)snapshot(r,file)}}/>
      </label>}
    {r.next_check&&<p>Scheduled recheck · {new Date(r.next_check).toLocaleString()}</p>}
    <strong>Attempt history</strong>
    {r.attempts.map((a,i)=><p key={i}>{new Date(a.checked_at).toLocaleString()} · {a.method} · {a.reason} {a.evidence.length>0 && ' — '+a.evidence.join(' / ')} {a.method==='Public ATS' && a.final_url}</p>)}
  </td></tr>}</>
}

function Feed({rows}){
  return <div className="grid sm:grid-cols-2 gap-5 p-5">
    {['Before validation','After validation'].map((label,i)=>{
      const jobs = !i ? rows : [...rows.filter(r=>r.status==='Active'),...rows.filter(r=>r.status==='Unverified')]
      return <div key={label}><h3>{label} · {jobs.length}</h3>
        {jobs.map(r=><div className="feedrow" key={r.url}><span className="truncate">{name(r)}</span>
          {i===1 && (r.status==='Unverified'?<span><Badge status="Unverified"/><small className="block">Lower priority</small></span>:<CircleCheck size={17} color="#078265"/>)}</div>)}
        {!jobs.length && <p className="py-5">All listings were removed.</p>}</div>
    })}
  </div>
}

function App(){
  const [value,setValue]=useState('')
  const [rows,setRows]=useState([])
  const [demo,setDemo]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [feed,setFeed]=useState(false)
  const [filter,setFilter]=useState('All')
  const file=useRef(null)
  const urls=clean(value)
  const selected=s=>rows.filter(r=>s==='All'||s===r.status)
  async function load(simulated){
    if (!simulated && (!urls.length || urls.length>25)) return setError('Enter between 1 and 25 unique URLs.')
    setBusy(true);setError('')
    try {
      const res=await fetch(simulated?'/api/demo':'/api/validate',simulated?{}:{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls})})
      if(!res.ok) throw Error()
      setRows(await res.json());setDemo(simulated);setFeed(false);setFilter('All')
    } catch {setError('Validation failed. Check the API connection and try again.')}
    finally {setBusy(false)}
  }
  useEffect(()=>{
    if(demo || busy || !rows.some(r=>r.next_check))return
    const timer=setInterval(async()=>{
      const due=rows.filter(r=>r.next_check && Date.parse(r.next_check)<=Date.now())
      if(!due.length)return
      try {
        const res=await fetch('/api/latest',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls:due.map(r=>r.url)})})
        if(!res.ok)throw Error()
        const updated=await res.json()
        setRows(old=>old.map(r=>updated.find(u=>u.url===r.url && u.checked_at>r.checked_at)||r))
      } catch {setError('Could not refresh scheduled checks. Retry manually.')}
    },15000)
    return ()=>clearInterval(timer)
  },[rows,demo,busy])
  async function snapshot(row,file){
    setError('')
    if(file.size>2000000)return setError('Choose a saved HTML page under 2 MB.')
    setBusy(true)
    try{
      const response=await fetch('/api/snapshot',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({url:row.url,html:await file.text(),saved:file.lastModified})})
      if(!response.ok)throw Error()
      const step=await response.json()
      setRows(old=>old.map(r=>r.url!==row.url?r:{...r,...step,title:step.title||r.title,cached:false,snapshot:true,
        next_check:step.status==='Unverified'?r.next_check:null,attempts:[...r.attempts,step].slice(-12)}))
      setFilter('All')
    }catch{setError('Use a recent HTML copy of the exact public job description with its original URL intact.')}
    finally{setBusy(false)}
  }
  async function recheck(row){
    setBusy(true);setError('')
    try{
      const response=demo?await fetch('/api/demo?index='+rows.indexOf(row)):
        await fetch('/api/validate',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({urls:[row.url],refresh:true})})
      if(!response.ok)throw Error()
      const [fresh]=await response.json()
      if(demo)fresh.attempts=[...row.attempts,...fresh.attempts].slice(-12)
      setRows(old=>old.map(r=>r.url===row.url?fresh:r))
    }catch{setError('Revalidation failed. Try again.')}
    finally{setBusy(false)}
  }
  async function upload(e){
    const f=e.target.files[0];e.target.value=''
    if(!f)return
    try {
      if(f.size>250000) throw Error()
      const {data,errors}=Papa.parse(await f.text(),{delimiter:',',skipEmptyLines:'greedy'})
      const index=data[0].findIndex(c=>/^(job[ _-]?)?url$/i.test(c.trim()))
      if(errors.length || (index<0 && data[0].length>1))throw Error()
      const links=data.slice(index>=0?1:0).map(row=>row[Math.max(index,0)]?.trim()).filter(Boolean)
      if(!links.length)throw Error()
      setValue(clean([value,...links].join('\n')).join('\n'));setError('')
    } catch {setError('Use a CSV under 250 KB with a URL column or one link per line.')}
  }
  return <>
    <header><div className="wrap flex justify-between items-center">
      <div className="brand"><span><CheckCheck size={23}/></span>Freshcheck</div>
      <button className="ghost" disabled={busy} onClick={()=>{if(demo){setRows([]);setDemo(false);setFilter('All');setFeed(false)}else load(true)}}>
        <FlaskConical size={16}/>{demo?'Exit demo':'Load demo'}</button>
    </div></header>
    <main className="wrap">
      <h1>Job freshness validator</h1>
      <p>Check job listings before they reach your recommendation feed.</p>
      <section className="entry">
        <div className="flex items-center justify-between"><label htmlFor="links"><Link2 size={17}/>Job URLs</label>
        <button className="upload" onClick={()=>file.current.click()} disabled={busy}><Upload size={15}/>Upload CSV</button></div>
        <input type="file" hidden accept=".csv" ref={file} onChange={upload}/>
        <textarea id="links" value={value} disabled={busy} onChange={e=>setValue(e.target.value)} placeholder="Paste job URLs here, one per line…"/>
        <div className="flex items-center justify-between gap-2">
        <small>{urls.length} / 25 URLs {value && <button className="ml-2 underline" disabled={busy} onClick={()=>{setValue('');setError('')}}>Clear</button>}</small>
        <button className="primary" disabled={busy} onClick={()=>load(false)}>{busy?<><LoaderCircle className="animate-spin" size={16}/>Checking…</>:<>Validate Jobs<ArrowRight size={16}/></>}</button></div>
        {error&&<p role="alert">{error}</p>}
      </section>
      <div className="flex justify-between items-center mb-3"><h2>Overview</h2>
        {demo&&<span className="demo"><FlaskConical size={14}/>Simulated demo data</span>}</div>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-5">
        {states.map((s,i)=>{const Icon=icons[i];return <section className="stat" key={s}>
          <span className={s}><Icon size={21}/></span><div><small>{i?s:'Total jobs'}</small><strong>{selected(s).length}</strong></div>
        </section>})}
      </div>
      <section className="overflow-hidden">
        <div className="tabs flex items-center gap-5 flex-wrap">
          <button aria-pressed={!feed} onClick={()=>setFeed(false)}><ListChecks size={17}/>Results</button>
          <button aria-pressed={feed} onClick={()=>setFeed(true)}><Columns2 size={16}/>Recommendation feed</button>
          {!feed&&<label className="select"><ListFilter size={15}/><select aria-label="Filter status" value={filter} onChange={e=>setFilter(e.target.value)}>
            {states.map(s=><option key={s} value={s}>{s==='All'?'All statuses':s}</option>)}</select></label>}
        </div>
        {busy?<p className="empty" role="status">Checking listings…</p>:!rows.length?<p className="empty">Add URLs or load the demo to see results.</p>:
        feed?<Feed rows={rows}/>:!selected(filter).length?<p className="empty">No matching listings.</p>:
        <div className="overflow-x-auto"><table><thead><tr>{['Job listing','Status','Evidence','Last checked',''].map(t=><th key={t}>{t}</th>)}</tr></thead>
          <tbody>{selected(filter).map(r=><Row key={r.url+r.checked_at} r={r} recheck={recheck} snapshot={demo?null:snapshot} busy={busy}/>)}</tbody></table></div>}
      </section>
    </main></>
}
createRoot(document.getElementById('root')).render(<App/>)
