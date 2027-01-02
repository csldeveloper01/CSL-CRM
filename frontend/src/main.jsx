import {useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {BrowserRouter,Navigate,Route,Routes,useLocation,useNavigate} from 'react-router-dom'
import {BarChart,Bar,XAxis,YAxis,Tooltip,ResponsiveContainer} from 'recharts'
import './index.css'
const me=()=>JSON.parse(sessionStorage.getItem('u')||'null')
const API_BASE_URL=(import.meta.env.VITE_API_BASE_URL||'').replace(/\/+$/,'')
const apiUrl=path=>`${API_BASE_URL}/api/${path.replace(/^\/+/,'')}`
async function api(path,body,method){
  const file=body instanceof FormData
  const r=await fetch(apiUrl(path),{method:method||(body?'POST':'GET'),headers:{Authorization:'Bearer '+(me()?.token||''),...(body&&!file&&{'Content-Type':'application/json'})},body:file?body:body&&JSON.stringify(body)})
  const d=await r.json().catch(()=>({}))
  if(r.status===401&&path!=='login'){sessionStorage.clear();location.reload()}
  if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Check the values entered')
  return d
}
function useEmployees(boss,onError){
  const [employees,setEmployees]=useState([])
  useEffect(()=>{
    if(!boss){setEmployees([]);return}
    let active=true
    const refresh=()=>api('users').then(users=>{
      if(active)setEmployees(users.filter(employee=>employee.role==='employee'))
    }).catch(error=>{if(active)onError(error.message)})
    refresh()
    const timer=setInterval(refresh,30000)
    return ()=>{active=false;clearInterval(timer)}
  },[boss,onError])
  return employees
}
const opts=s=>s.split(',')
const durationLabel=seconds=>`${Math.floor(Number(seconds||0)/3600)}h ${Math.floor(Number(seconds||0)%3600/60)}m`
const attendanceTime=value=>new Date(value).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})
const attendanceClock=value=>new Date(value).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata'})
const nextKolkataMidnight=()=>{
  const parts=new Intl.DateTimeFormat('en-US',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date())
  const values=Object.fromEntries(parts.map(part=>[part.type,part.value]))
  return Date.UTC(Number(values.year),Number(values.month)-1,Number(values.day)+1)-330*60*1000
}
const FORMS={
 leads:['Add lead',[['name'],['phone'],['college'],['department'],['academic_year'],['interest'],['source'],['notes']]],
 calls:['Log call',[['lead_id','number'],['source',opts('Office Phone,CSL SIM,Personal SIM Backup')],['outcome',opts('Answered,Not Answered,Busy,Switched Off,Call Back Requested,Interested,Not Interested')],['duration_sec','number'],['followup_date','date'],['notes']]],
 projects:['Submit project',[['lead_id','number'],['title'],['category'],['team_size','number'],['team_members'],['total','number']]],
 payments:['Submit payment',[['project_id','project'],['milestone_id','milestone'],['paid_on','date'],['amount','number'],['mode',opts('UPI,Bank Transfer,Cash')],['reference'],['screenshot','file']]]}
const label=k=>k.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase())
function download(rows,name){
  const cell=v=>{let s=String(v??'');if(/^[=+\-@]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'}
  const csv=[Object.keys(rows[0]),...rows.map(Object.values)].map(r=>r.map(cell).join(',')).join('\n')
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+csv]));a.download=name+'.csv';a.click()
}
const Table=({rows,actions,renderCell})=>!rows.length?<p className="p-4">No records yet.</p>:
 <div className="overflow-x-auto bg-white rounded border border-slate-200"><table className="w-full text-sm whitespace-nowrap">
 <thead className="bg-[#0b1f44] text-white"><tr>{Object.keys(rows[0]).map(k=><th key={k} className="p-2 text-left">{label(k)}</th>)}{actions&&<th/>}</tr></thead>
 <tbody>{rows.map((r,i)=><tr key={i} className="border-t border-slate-100">{Object.entries(r).map(([k,v],j)=><td key={j} className="p-2">{renderCell?renderCell(k,v,r):v}</td>)}{actions&&<td className="p-2">{actions(r)}</td>}</tr>)}</tbody></table></div>

function PasswordField({name,placeholder,minLength}){
  const [visible,setVisible]=useState(false)
  return <div className="relative">
   <input className="pr-12" name={name} type={visible?'text':'password'} placeholder={placeholder} minLength={minLength} required/>
   <button type="button" aria-label={visible?'Hide password':'Show password'} aria-pressed={visible}
    className="absolute right-2 top-1/2 -translate-y-1/2 !bg-transparent !px-2 !py-1 !text-slate-600"
    onClick={()=>setVisible(value=>!value)}>
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
     {visible?<><path d="M3 3l18 18"/><path d="M10.6 10.6a2 2 0 002.8 2.8"/><path d="M9.9 5.2A10.7 10.7 0 0112 5c5.5 0 9.5 7 9.5 7a16 16 0 01-3 3.7M6.2 6.2C3.9 7.8 2.5 12 2.5 12s3.5 7 9.5 7a10 10 0 004-.8"/></>:<><path d="M2.5 12s3.5-7 9.5-7 9.5 7 9.5 7-3.5 7-9.5 7-9.5-7-9.5-7Z"/><circle cx="12" cy="12" r="2.5"/></>}
    </svg>
   </button>
  </div>
}

function Records({kind,boss}){
  const [rows,setRows]=useState([]),[paymentLedger,setPaymentLedger]=useState([]),[referralBonuses,setReferralBonuses]=useState([]),[leadEdits,setLeadEdits]=useState({}),[conversionLead,setConversionLead]=useState(null),[page,setPage]=useState(0),[search,setSearch]=useState(''),[msg,setMsg]=useState(''),[importIssues,setImportIssues]=useState([]),[assignmentSummary,setAssignmentSummary]=useState(null),[leadEmployeeFilter,setLeadEmployeeFilter]=useState(''),[distributing,setDistributing]=useState(false),[screenshot,setScreenshot]=useState(''),[paymentProjects,setPaymentProjects]=useState([]),[paymentMilestones,setPaymentMilestones]=useState([]),[selectedMilestone,setSelectedMilestone]=useState(null)
  const users=useEmployees(boss,setMsg)
  const employeeFilter=boss&&kind==='leads'&&leadEmployeeFilter?`&assigned_to=${leadEmployeeFilter}`:''
  const load=(preserveEdits=false)=>api(`list/${kind}?page=${page}&search=${encodeURIComponent(search)}${employeeFilter}`).then(result=>{
    setRows(result)
    if(kind==='leads'&&!boss)setLeadEdits(current=>Object.fromEntries(result.map(row=>[row.id,preserveEdits&&current[row.id]?current[row.id]:{status:row.status,next_followup:row.next_followup||''}])))
  }).catch(e=>setMsg(e.message))
  const loadAssignmentSummary=()=>api('leads/assignment-summary').then(summary=>{
    setAssignmentSummary(summary)
    setLeadEmployeeFilter(current=>summary.employees.some(employee=>String(employee.id)===current)?current:'')
  }).catch(e=>setMsg(e.message))
  const distributeUnassigned=async()=>{
    const count=assignmentSummary?.unassigned_count||0
    const employeeCount=assignmentSummary?.employees.length||0
    if(!count||!employeeCount)return
    if(!window.confirm(`Distribute ${count} unassigned leads evenly across ${employeeCount} active employees? Already assigned leads will not change.`))return
    setDistributing(true);setMsg('')
    try{
      const result=await api('leads/distribute-unassigned',{},'POST')
      const breakdown=Object.entries(result.distribution).map(([name,assigned])=>`${name}: ${assigned}`).join(', ')
      setMsg(result.assigned?`Assigned ${result.assigned} leads${breakdown?` · ${breakdown}`:''}.`:'No unassigned leads remain.')
      await Promise.all([load(),loadAssignmentSummary()])
    }catch(error){setMsg(error.message)}
    finally{setDistributing(false)}
  }
  const rebalanceLeads=async()=>{
    const total=assignmentSummary?.total_count||0
    const employeeCount=assignmentSummary?.employees.length||0
    if(!total||!employeeCount)return
    if(!window.confirm(`Reassign all ${total} leads across ${employeeCount} active employees? This changes existing lead ownership, including leads already assigned. Admissions records are not affected.`))return
    setDistributing(true);setMsg('')
    try{
      const result=await api('leads/rebalance',{},'POST')
      const breakdown=Object.entries(result.distribution).map(([name,count])=>`${name}: ${count}`).join(', ')
      setMsg(`Rebalanced ${result.total} leads; changed ${result.changed} assignments${breakdown?` · ${breakdown}`:''}.`)
      await Promise.all([load(),loadAssignmentSummary()])
    }catch(error){setMsg(error.message)}
    finally{setDistributing(false)}
  }
  const loadReferralBonuses=()=>api('management/referral-bonuses').then(setReferralBonuses).catch(e=>setMsg(e.message))
  const loadPaymentLedger=()=>api(`management/project-payments?page=${page}&search=${encodeURIComponent(search)}`).then(setPaymentLedger).catch(e=>setMsg(e.message))
  useEffect(()=>{
   load()
   if(boss&&kind==='payments')loadPaymentLedger()
   const timer=setInterval(()=>{
    load(true)
    if(boss&&kind==='payments')loadPaymentLedger()
    if(boss&&kind==='leads')loadAssignmentSummary()
   },30000)
   return ()=>clearInterval(timer)
  },[page,search,boss,kind,leadEmployeeFilter])
  useEffect(()=>{
   if(boss&&kind==='leads'){
    loadAssignmentSummary()
    loadReferralBonuses()
   }
  },[boss,kind])
  useEffect(()=>{if(kind==='payments'&&!boss)api('projects').then(setPaymentProjects).catch(e=>setMsg(e.message))},[kind,boss])
  const run=async f=>{try{const d=await f();setImportIssues(d.issues||[]);setMsg(d.added!==undefined?`Added ${d.added}, skipped ${d.skipped}${d.distribution?' · '+Object.entries(d.distribution).map(([name,count])=>`${name}: ${count}`).join(', '):''}`:'Saved');load();if(boss&&kind==='payments')loadPaymentLedger();if(boss&&kind==='leads')loadAssignmentSummary()}catch(e){setMsg(e.message)}}
  const submit=e=>{e.preventDefault();const form=e.target;const d=kind==='payments'?new FormData(form):Object.fromEntries([...new FormData(form)].filter(([,v])=>v!==''));run(async()=>{const r=await api(kind,d);form.reset();setPaymentMilestones([]);setSelectedMilestone(null);return r})}
  const chooseProject=async projectId=>{
    setPaymentMilestones([]);setSelectedMilestone(null)
    if(!projectId)return
    try{setPaymentMilestones(await api(`projects/${projectId}/milestones`))}
    catch(error){setMsg(error.message)}
  }
  const openScreenshot=async id=>{
    try{
      const r=await fetch(apiUrl(`payments/${id}/screenshot`),{headers:{Authorization:'Bearer '+(me()?.token||'')}})
      if(!r.ok){const d=await r.json().catch(()=>({}));throw Error(d.detail||'Could not load screenshot')}
      setScreenshot(URL.createObjectURL(await r.blob()))
    }catch(e){setMsg(e.message)}
  }
  const editLead=(id,field,value)=>setLeadEdits(current=>({...current,[id]:{...current[id],[field]:value}}))
  const saveLead=async row=>{
    const edit=leadEdits[row.id]
    setMsg('')
    try{
      await api(`leads/${row.id}/status`,{
        status:edit.status,next_followup:edit.status==='Follow-up Required'?edit.next_followup||null:null
      },'PATCH')
      setMsg(`${row.name}'s lead status was updated.`);await load()
    }catch(error){setMsg(error.message)}
  }
  const submitReferral=async event=>{
    event.preventDefault();setMsg('')
    const form=event.target,values=Object.fromEntries(new FormData(form))
    try{
      const result=await api('leads/referrals',values)
      form.reset();setMsg(result.message);setPage(0);await load()
    }catch(error){setMsg(error.message)}
  }
  const submitConversion=async event=>{
    event.preventDefault();setMsg('')
    const form=event.target,values=Object.fromEntries(new FormData(form))
    try{
      await api('projects',{
        lead_id:conversionLead.id,title:values.title,category:values.category,
        team_size:Number(values.team_size||1),team_members:values.team_members,total:Number(values.total)
      })
      const name=conversionLead.name
      setConversionLead(null);setMsg(`Project submitted for ${name}. The lead will be marked Converted after management approval.`)
      await load()
    }catch(error){setMsg(error.message)}
  }
  const [title,fields]=FORMS[kind]
  const actions=boss&&kind==='leads'?r=><select value={r.assigned_to||''} onChange={e=>run(()=>api('leads/'+r.id,{assigned_to:+e.target.value},'PATCH'))}><option value="" disabled>Assign</option>{users.filter(u=>u.role==='employee').map(u=><option key={u.id} value={u.id}>{u.name}</option>)}</select>
   :!boss&&kind==='leads'?r=><div className="flex gap-2"><button type="button" disabled={r.status==='Converted'} onClick={()=>saveLead(r)}>Save status</button><button type="button" disabled={r.status==='Converted'} onClick={()=>setConversionLead(r)}>Convert</button></div>
   :(kind==='projects'&&boss&&r_pending('approval'))||(kind==='payments'&&boss&&r_pending('status'))
  function r_pending(col){return r=>r[col]==='Pending'&&<div className="flex gap-2">{['approve','reject'].map(d=><button key={d} onClick={()=>{const remarks=prompt('Remarks (for payments, the bank/UPI credit matched)');if(remarks!==null)run(()=>api(`${kind}/${r.id}/review`,{decision:d,remarks}))}}>{label(d)}</button>)}</div>}
  return <div className="space-y-4">
   {!boss&&kind!=='leads'&&<form onSubmit={submit} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 bg-white p-4 rounded border border-slate-200">
    {fields.map(([k,t])=><label key={k} className="text-sm">{label(k)}{
     Array.isArray(t)?<select name={k}>{t.map(o=><option key={o}>{o}</option>)}</select>:
     kind==='payments'&&k==='project_id'?<select name={k} required defaultValue="" onChange={e=>chooseProject(e.target.value)}>
      <option value="" disabled>Select project</option>{paymentProjects.map(project=><option key={project.id} value={project.id}>#{project.id} {project.title} · {project.student}</option>)}
     </select>:
     kind==='payments'&&k==='milestone_id'?<select name={k} required defaultValue="" onChange={e=>setSelectedMilestone(paymentMilestones.find(milestone=>milestone.id===Number(e.target.value))||null)}>
      <option value="" disabled>Select payment milestone</option>{paymentMilestones.filter(milestone=>milestone.status==='Due').map(milestone=><option key={milestone.id} value={milestone.id}>{milestone.name} · ₹{milestone.amount}</option>)}
     </select>:
     kind==='payments'&&k==='amount'?<input name={k} type="number" step="0.01" value={selectedMilestone?.amount||''} readOnly required/>:
     <><input name={k} type={t||'text'} step={t==='file'?undefined:'any'} accept={t==='file'?'.jpg,.jpeg,.png,.webp':undefined} required={['name','phone','lead_id','project_id','milestone_id','title','total','amount','paid_on','screenshot'].includes(k)}/>{k==='screenshot'&&<span className="block text-xs text-slate-500">JPEG, PNG, or WebP; up to 8 MB</span>}</>
    }</label>)}
    <button className="self-end">{title}</button></form>}
   {boss&&kind!=='leads'&&<p className="rounded border border-slate-200 bg-white p-3 text-sm text-slate-600">Management view only. Employees submit {kind}; use this list to monitor activity{kind==='projects'||kind==='payments'?', review, and approve or reject pending items':''}.</p>}
   {boss&&kind==='leads'&&<label className="block text-sm">Import Excel and distribute leads equally to active employees (required: name, phone/number; optional: college, email/mail ID, department)
    <input type="file" accept=".xlsx" onChange={e=>{const file=e.target.files[0];if(file){setImportIssues([]);const form=new FormData();form.append('file',file);run(()=>api('leads/import-xlsx',form))}e.target.value=''}}/>
    <span className="text-xs text-slate-500">The uploader must be management. Duplicate phone numbers are skipped. Rows missing a name or valid phone are not imported and are reported with NIL values.</span>
   </label>}
   {boss&&kind==='leads'&&importIssues.length>0&&<details className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
    <summary className="cursor-pointer font-medium">Import rows not added ({importIssues.length})</summary>
    <div className="mt-2 overflow-x-auto">
     <table className="w-full text-left">
      <thead><tr><th className="p-1">Excel row</th><th className="p-1">Name</th><th className="p-1">Phone</th><th className="p-1">Issue</th></tr></thead>
      <tbody>{importIssues.map((issue,index)=><tr key={`${issue.row}-${index}`} className="border-t border-amber-200">
       <td className="p-1">{issue.row}</td><td className="p-1">{issue.name}</td><td className="p-1">{issue.phone}</td><td className="p-1">{issue.issue}{issue.source_phone?` (${issue.source_phone})`:''}</td>
      </tr>)}</tbody>
     </table>
    </div>
   </details>}
   {!boss&&kind==='leads'&&<section className="space-y-3 rounded border border-slate-200 bg-white p-4">
    <div><h2 className="font-semibold">Refer a friend</h2><p className="text-sm text-slate-600">Add a referred student as your lead. Management reviews and tracks referral bonuses after project approval.</p></div>
    <form onSubmit={submitReferral} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
     <input name="name" placeholder="Friend's name" required/><input name="phone" placeholder="Phone number" required/>
     <input name="college" placeholder="College"/><input name="department" placeholder="Department"/>
     <input name="email" type="email" placeholder="Email (optional)"/><button className="self-end">Add referral</button>
    </form>
   </section>}
   {boss&&kind==='leads'&&assignmentSummary&&<section className="space-y-3 rounded border border-slate-200 bg-white p-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
     <div><h2 className="font-semibold">Lead assignment totals</h2><p className="text-sm text-slate-600">{assignmentSummary.total_count} total · {assignmentSummary.unassigned_count} unassigned{assignmentSummary.inactive_assigned_count?` · ${assignmentSummary.inactive_assigned_count} linked to inactive accounts`:''}</p></div>
     <div className="flex flex-wrap items-end gap-3">
      <button type="button" disabled={distributing||!assignmentSummary.unassigned_count||!assignmentSummary.employees.length} onClick={distributeUnassigned}>
       {distributing?'Distributing…':`Distribute ${assignmentSummary.unassigned_count} unassigned`}
      </button>
      <button type="button" className="!bg-red-700" disabled={distributing||!assignmentSummary.total_count||!assignmentSummary.employees.length} onClick={rebalanceLeads}>
       {distributing?'Working…':`Rebalance all ${assignmentSummary.total_count} leads`}
      </button>
      <label className="text-sm">Filter by employee
       <select value={leadEmployeeFilter} onChange={event=>{setLeadEmployeeFilter(event.target.value);setPage(0)}}>
        <option value="">All employees ({assignmentSummary.total_count})</option>
        {assignmentSummary.employees.map(employee=><option key={employee.id} value={employee.id}>{employee.name} — {employee.assigned_count} leads</option>)}
       </select>
      </label>
     </div>
    </div>
    <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
     {assignmentSummary.employees.map(employee=><button key={employee.id} type="button" aria-pressed={leadEmployeeFilter===String(employee.id)}
      className={leadEmployeeFilter===String(employee.id)?'!bg-[#c9a227] !text-[#0b1f44]':'text-left'}
      onClick={()=>{setLeadEmployeeFilter(leadEmployeeFilter===String(employee.id)?'':String(employee.id));setPage(0)}}>
      {employee.name} · {employee.assigned_count} leads
     </button>)}
    </div>
   </section>}
   <p role="status">{msg}</p>
   <div className="flex flex-wrap gap-2"><input placeholder="Search" onChange={e=>{setSearch(e.target.value);setPage(0)}}/>
    {boss&&kind==='payments'?<><button disabled={!paymentLedger.length} onClick={()=>download(paymentLedger,'project-payment-ledger')}>Export all milestones</button><button disabled={!rows.length} onClick={()=>download(rows,'payment-submissions')}>Export submissions</button></>:
     <button disabled={!rows.length} onClick={()=>download(rows,kind)}>Export</button>}
    <button disabled={!page} onClick={()=>setPage(page-1)}>Previous</button><button disabled={rows.length<50&&paymentLedger.length<50} onClick={()=>setPage(page+1)}>Next</button></div>
   {boss&&kind==='payments'&&<section className="space-y-2">
    <h2 className="text-lg font-semibold">Project payment milestones · all teams</h2>
    <p className="text-sm text-slate-600">One row for every project payment milestone, including due payments that employees have not submitted yet.</p>
    {paymentLedger.length?<Table rows={paymentLedger} renderCell={(k,v,r)=>k==='has_screenshot'?(v&&r.payment_id?<button type="button" onClick={()=>openScreenshot(r.payment_id)}>View screenshot</button>:'No screenshot'):v}/>:
     <p className="rounded border border-slate-200 bg-white p-4 text-sm">No project payment milestones yet. When an employee submits a project and management assigns its team in Projects, all four milestones will appear here.</p>}
   </section>}
   {boss&&kind==='payments'&&<h2 className="text-lg font-semibold">Employee payment submissions</h2>}
   {boss&&kind==='leads'&&<section className="space-y-2 rounded border border-slate-200 bg-white p-4">
    <h2 className="font-semibold">Referral bonus ledger · management only</h2>
    <p className="text-sm text-slate-600">₹500 is awarded to the referring employee when the referred student's project is approved.</p>
    {referralBonuses.length?<Table rows={referralBonuses}/>:<p className="text-sm text-slate-600">No approved referred projects have earned a bonus yet.</p>}
   </section>}
   <Table rows={rows} actions={actions||null} renderCell={kind==='payments'?(k,v,r)=>k==='has_screenshot'?(v?<button type="button" onClick={()=>openScreenshot(r.id)}>View screenshot</button>:'No screenshot'):v:
    kind==='leads'&&!boss?(k,v,r)=>k==='status'?<select aria-label={`${r.name} lead status`} disabled={r.status==='Converted'} value={leadEdits[r.id]?.status||r.status} onChange={event=>{
      if(event.target.value==='Converted')setConversionLead(r)
      else editLead(r.id,'status',event.target.value)
     }}>{['New','Not Contacted','Contacted','Interested','Follow-up Required','Not Interested','Converted'].map(status=><option key={status} value={status}>{status==='Converted'&&r.status!=='Converted'?'Convert — submit project':status}</option>)}</select>:
     k==='next_followup'?<input aria-label={`${r.name} follow-up date`} disabled={r.status==='Converted'} type="date" value={leadEdits[r.id]?.next_followup||''} onChange={event=>editLead(r.id,'next_followup',event.target.value)}/>:v:undefined}/>
   {conversionLead&&<div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={()=>setConversionLead(null)}>
    <form onSubmit={submitConversion} className="w-full max-w-xl space-y-3 rounded-xl bg-white p-5" onClick={event=>event.stopPropagation()}>
     <div><h2 className="text-lg font-semibold">Submit project for {conversionLead.name}</h2><p className="text-sm text-slate-600">Management approval changes the lead to Converted.</p></div>
     <label className="block text-sm">Project title<input name="title" minLength={3} defaultValue={`${conversionLead.name} project`} required/></label>
     <label className="block text-sm">Category<input name="category"/></label>
     <label className="block text-sm">Team size<input name="team_size" type="number" min="1" defaultValue="1"/></label>
     <label className="block text-sm">Team members<input name="team_members"/></label>
     <label className="block text-sm">Total project value<input name="total" type="number" min="0.04" step="0.01" required/></label>
     <div className="flex justify-end gap-2"><button type="button" className="!bg-slate-200 !text-slate-900" onClick={()=>setConversionLead(null)}>Cancel</button><button>Submit project</button></div>
    </form>
   </div>}
   {screenshot&&<div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={()=>{URL.revokeObjectURL(screenshot);setScreenshot('')}}>
    <div className="max-h-full max-w-4xl rounded bg-white p-3" onClick={e=>e.stopPropagation()}><button className="mb-2" onClick={()=>{URL.revokeObjectURL(screenshot);setScreenshot('')}}>Close</button><img src={screenshot} alt="Uploaded payment screenshot" className="max-h-[80vh] max-w-full object-contain"/></div>
   </div>}</div>
}

const ADMISSION_STAGES=['New','Contacted','Interested','Counseling','Application Started','Documents Pending','Admitted/Enrolled','Not Proceeding']
function Admissions({boss}){
  const [rows,setRows]=useState([]),[schools,setSchools]=useState([]),[edits,setEdits]=useState({}),[page,setPage]=useState(0),[search,setSearch]=useState(''),[school,setSchool]=useState(''),[message,setMessage]=useState('')
  const employees=useEmployees(boss,setMessage)
  const load=(preserveEdits=false)=>api(`admissions?page=${page}&search=${encodeURIComponent(search)}&school=${encodeURIComponent(school)}`).then(records=>{
    setRows(records)
    setEdits(current=>Object.fromEntries(records.map(record=>[record.id,preserveEdits&&current[record.id]?current[record.id]:{stage:record.stage,follow_up_date:record.follow_up_date||'',notes:record.notes||'',
      assigned_college:record.assigned_college||'',college_fee:record.college_fee||'0',fee_received:record.fee_received||'0'}])))
  })
  useEffect(()=>{
    load().catch(error=>setMessage(error.message))
    const timer=setInterval(()=>load(true).catch(error=>setMessage(error.message)),30000)
    return ()=>clearInterval(timer)
  },[page,search,school])
  useEffect(()=>{api('admissions/schools').then(result=>setSchools(result.map(row=>row.school_name))).catch(error=>setMessage(error.message))},[])
  const updateField=(id,field,value)=>setEdits(current=>({...current,[id]:{...current[id],[field]:value}}))
  const saveRecord=async record=>{
    setMessage('')
    try{
      const edit=edits[record.id]
      await api(`admissions/${record.id}`,{stage:edit.stage,follow_up_date:edit.follow_up_date||null,notes:edit.notes})
      if(boss)await api(`admissions/${record.id}/college`,{
        assigned_college:edit.assigned_college,college_fee:Number(edit.college_fee||0),fee_received:Number(edit.fee_received||0)
      },'PATCH')
      setMessage(`${record.student_name}'s admissions record was updated.`)
      await load()
    }catch(error){setMessage(error.message)}
  }
  const assignRecord=async(record,assignedTo)=>{
    setMessage('')
    try{await api(`admissions/${record.id}/assign`,{assigned_to:Number(assignedTo)},'PATCH');await load();setMessage(`${record.student_name}'s record was reassigned.`)}
    catch(error){setMessage(error.message)}
  }
  const importWorkbook=async event=>{
    const file=event.target.files[0]
    if(!file)return
    setMessage('')
    try{
      const form=new FormData();form.append('file',file)
      const result=await api('admissions/import-xlsx',form)
      setMessage(`Imported ${result.added}, skipped ${result.skipped}${Object.keys(result.distribution).length?' · '+Object.entries(result.distribution).map(([name,count])=>`${name}: ${count}`).join(', '):''}`)
      setPage(0)
      if(page===0)await load()
    }catch(error){setMessage(error.message)}
    finally{event.target.value=''}
  }
  return <div className="space-y-4">
   <header className="rounded-xl bg-[#0b1f44] p-5 text-white">
    <h2 className="text-2xl font-semibold">Admissions</h2>
    <p className="mt-1 text-sm text-slate-200">{boss?'Import student enquiries, assign employees, and monitor applications.':'Update the stage and follow-up notes for your assigned students.'}</p>
   </header>
   {boss&&<section className="rounded border border-slate-200 bg-white p-4">
    <label className="block text-sm font-medium">Import Excel and distribute students among approved employees
     <input className="mt-2 block" type="file" accept=".xlsx" onChange={importWorkbook}/>
    </label>
    <p className="mt-1 text-xs text-slate-500">Required columns: school name, student name, phone, city, preferred college. Duplicate or incomplete rows are skipped; use .xlsx.</p>
   </section>}
   <p role="status" className="text-sm">{message}</p>
   <div className="flex flex-wrap gap-2">
    <input aria-label="Search admissions" placeholder="Search admissions" value={search} onChange={event=>{setSearch(event.target.value);setPage(0)}}/>
    <select aria-label="Filter by school" value={school} onChange={event=>{setSchool(event.target.value);setPage(0)}}><option value="">All schools</option>{schools.map(name=><option key={name}>{name}</option>)}</select>
    <button disabled={!rows.length} onClick={()=>download(rows,'admissions')}>Export CSV</button>
    <button disabled={!page} onClick={()=>setPage(page-1)}>Previous</button>
    <button disabled={rows.length<50} onClick={()=>setPage(page+1)}>Next</button>
   </div>
   {!rows.length?<p className="rounded border border-slate-200 bg-white p-4">No admissions records yet.</p>:
    <div className="overflow-x-auto rounded border border-slate-200 bg-white"><table className="w-full text-sm">
     <thead className="bg-[#0b1f44] text-white"><tr>{['School','Student','Phone','City','Preferred college','Assigned college','Stage','Follow-up','Notes',...(boss?['College fee','Fee received','Fee balance']:[]),'Payment status',...(boss?['Employee']:[]),''].map(column=><th key={column} className="p-2 text-left">{column}</th>)}</tr></thead>
     <tbody>{rows.map(record=><tr key={record.id} className="border-t border-slate-100 align-top">
      <td className="p-2">{record.school_name}</td><td className="p-2">{record.student_name}</td><td className="p-2">{record.phone}</td>
      <td className="p-2">{record.city}</td><td className="p-2">{record.preferred_college}</td>
      <td className="min-w-44 p-2">{boss?<input aria-label={`${record.student_name} assigned college`} value={edits[record.id]?.assigned_college||''} onChange={event=>updateField(record.id,'assigned_college',event.target.value)}/>:record.assigned_college||'Not assigned'}</td>
      <td className="min-w-44 p-2"><select aria-label={`${record.student_name} stage`} value={edits[record.id]?.stage||record.stage} onChange={event=>updateField(record.id,'stage',event.target.value)}>
       {ADMISSION_STAGES.map(stage=><option key={stage}>{stage}</option>)}
      </select></td>
      <td className="min-w-36 p-2"><input aria-label={`${record.student_name} follow-up date`} type="date" value={edits[record.id]?.follow_up_date||''} onChange={event=>updateField(record.id,'follow_up_date',event.target.value)}/></td>
      <td className="min-w-48 p-2"><input aria-label={`${record.student_name} notes`} value={edits[record.id]?.notes||''} onChange={event=>updateField(record.id,'notes',event.target.value)}/></td>
      {boss&&<><td className="min-w-32 p-2"><input aria-label={`${record.student_name} college fee`} type="number" min="0" step="0.01" value={edits[record.id]?.college_fee??'0'} onChange={event=>updateField(record.id,'college_fee',event.target.value)}/></td>
       <td className="min-w-32 p-2"><input aria-label={`${record.student_name} fee received`} type="number" min="0" step="0.01" value={edits[record.id]?.fee_received??'0'} onChange={event=>updateField(record.id,'fee_received',event.target.value)}/></td>
       <td className="p-2">₹{Number(edits[record.id]?.college_fee||0)-Number(edits[record.id]?.fee_received||0)}</td></>}
      <td className="p-2">{Number(edits[record.id]?.college_fee||0)>0&&Number(edits[record.id]?.fee_received||0)>=Number(edits[record.id]?.college_fee||0)?'Received':Number(edits[record.id]?.fee_received||0)>0?'Partial':'Pending'}</td>
      {boss&&<td className="min-w-36 p-2"><select aria-label={`Assign ${record.student_name}`} value={record.assigned_to||''} onChange={event=>assignRecord(record,event.target.value)}>
       <option value="" disabled>Unassigned</option>{employees.map(employee=><option key={employee.id} value={employee.id}>{employee.name}</option>)}
      </select></td>}
      <td className="p-2"><button type="button" onClick={()=>saveRecord(record)}>Save</button></td>
     </tr>)}</tbody>
    </table></div>}
  </div>
}

const PROJECT_STAGES=['Converted','Started','Content Writing','Development','Testing','Final Demonstration','Completed','On Hold']
function Projects({boss}){
  const [rows,setRows]=useState([]),[teamEdits,setTeamEdits]=useState({}),[progressEdits,setProgressEdits]=useState({}),[page,setPage]=useState(0),[search,setSearch]=useState(''),[message,setMessage]=useState('')
  const employees=useEmployees(boss,setMessage)
  const load=(preserveEdits=false)=>api(`projects?page=${page}&search=${encodeURIComponent(search)}`).then(projects=>{
    setRows(projects)
    setTeamEdits(current=>Object.fromEntries(projects.map(project=>[project.id,preserveEdits&&current[project.id]?current[project.id]:{
      converted_by_id:project.converted_by_id||'',developer_id:project.developer_id||'',content_writer_id:project.content_writer_id||''
    }])))
    setProgressEdits(current=>Object.fromEntries(projects.map(project=>[project.id,preserveEdits&&current[project.id]?current[project.id]:{project_status:project.project_status,github_url:project.github_url||''}])))
  })
  useEffect(()=>{
    load().catch(error=>setMessage(error.message))
    const timer=setInterval(()=>load(true).catch(error=>setMessage(error.message)),30000)
    return ()=>clearInterval(timer)
  },[page,search])
  const editTeam=(id,key,value)=>setTeamEdits(current=>({...current,[id]:{...current[id],[key]:value}}))
  const editProgress=(id,key,value)=>setProgressEdits(current=>({...current,[id]:{...current[id],[key]:value}}))
  const saveTeam=async project=>{
    setMessage('')
    try{
      const team=teamEdits[project.id]
      await api(`projects/${project.id}/team`,{
        converted_by:Number(team.converted_by_id),developer_id:team.developer_id?Number(team.developer_id):null,
        content_writer_id:team.content_writer_id?Number(team.content_writer_id):null
      },'PATCH')
      await load();setMessage(`Assignments saved for ${project.title}.`)
    }catch(error){setMessage(error.message)}
  }
  const saveProgress=async project=>{
    setMessage('')
    try{
      const progress=progressEdits[project.id],body={project_status:progress.project_status}
      if(project.can_edit_github)body.github_url=progress.github_url
      await api(`projects/${project.id}/progress`,body,'PATCH')
      await load();setMessage(`Project progress saved for ${project.title}.`)
    }catch(error){setMessage(error.message)}
  }
  const review=async(project,decision)=>{
    const remarks=prompt(decision==='approve'?'Optional approval note':'Reason for rejecting this project')
    if(remarks===null)return
    setMessage('')
    try{
      await api(`projects/${project.id}/review`,{decision,remarks})
      await load();setMessage(`${project.title} ${decision==='approve'?'approved':'rejected'}.`)
    }catch(error){setMessage(error.message)}
  }
  const submitProject=async event=>{
    event.preventDefault();setMessage('')
    const form=event.target,values=Object.fromEntries(new FormData(form))
    try{
      await api('projects',{lead_id:Number(values.lead_id),title:values.title,category:values.category,team_size:Number(values.team_size||1),team_members:values.team_members,total:Number(values.total)})
      form.reset();await load();setMessage('Project submitted for management review.')
    }catch(error){setMessage(error.message)}
  }
  const exportRows=rows.map(({payment_milestones,...project})=>({...project,
    payment_plan:payment_milestones.map(item=>`${item.name}: ${item.amount} (${item.status})`).join('; ')}))
  return <div className="space-y-4">
   <header className="rounded-xl bg-[#0b1f44] p-5 text-white">
    <h2 className="text-2xl font-semibold">Project delivery</h2>
    <p className="mt-1 text-sm text-slate-200">{boss?'Track conversions, delivery owners, milestones, and GitHub links.':'Update delivery progress for projects assigned to you.'}</p>
   </header>
   {!boss&&<form onSubmit={submitProject} className="grid gap-2 rounded border border-slate-200 bg-white p-4 sm:grid-cols-2 lg:grid-cols-4">
    <label className="text-sm">Lead ID<input name="lead_id" type="number" min="1" required/></label>
    <label className="text-sm">Project title<input name="title" minLength="3" required/></label>
    <label className="text-sm">Category<input name="category"/></label>
    <label className="text-sm">Team size<input name="team_size" type="number" min="1" defaultValue="1"/></label>
    <label className="text-sm">Team members<input name="team_members"/></label>
    <label className="text-sm">Total project value<input name="total" type="number" min="0.04" step="0.01" required/></label>
    <button className="self-end">Submit project</button>
   </form>}
   <p role="status" className="text-sm">{message}</p>
   <div className="flex flex-wrap gap-2">
    <input aria-label="Search projects" placeholder="Search projects" value={search} onChange={event=>{setSearch(event.target.value);setPage(0)}}/>
    <button disabled={!rows.length} onClick={()=>download(exportRows,'projects')}>Export CSV</button>
    <button disabled={!page} onClick={()=>setPage(page-1)}>Previous</button>
    <button disabled={rows.length<50} onClick={()=>setPage(page+1)}>Next</button>
   </div>
   {!rows.length?<p className="rounded border border-slate-200 bg-white p-4">No project records yet.</p>:<div className="space-y-3">
    {rows.map(project=><article key={project.id} className="space-y-3 rounded border border-slate-200 bg-white p-4">
     <div className="flex flex-wrap items-start justify-between gap-2">
      <div><h3 className="font-semibold">{project.title}</h3><p className="text-sm text-slate-600">{project.student} · {project.college||'College not recorded'}</p></div>
      <div className="flex items-center gap-2 text-sm"><span>Project review:</span><strong>{project.approval}</strong>
       {boss&&project.approval==='Pending'&&<><button type="button" onClick={()=>review(project,'approve')}>Approve</button><button type="button" onClick={()=>review(project,'reject')}>Reject</button></>}
      </div>
     </div>
     <div className="grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
      <div>Converted by: {project.converted_by||'Not assigned'}</div>
      <div>Developer: {project.developer||'Not assigned'}</div>
      <div>Content writer: {project.content_writer||'Not assigned'}</div>
      <div>Project value: ₹{project.total}</div>
     </div>
     {boss&&<div className="grid gap-2 rounded bg-slate-50 p-3 sm:grid-cols-2 lg:grid-cols-4">
      {[
       ['converted_by_id','Converted by'],['developer_id','Assigned developer'],['content_writer_id','Assigned content writer']
      ].map(([field,labelText])=><label key={field} className="text-sm">{labelText}
       <select value={teamEdits[project.id]?.[field]||''} onChange={event=>editTeam(project.id,field,event.target.value)}>
        <option value="" disabled>Select employee</option>{employees.map(employee=><option key={employee.id} value={employee.id}>{employee.name}</option>)}
       </select>
      </label>)}
      <button type="button" className="self-end" onClick={()=>saveTeam(project)}>Save assignments</button>
     </div>}
     <div className="grid gap-2 sm:grid-cols-2">
      <label className="text-sm">Project status
       {project.can_update||boss?<select value={progressEdits[project.id]?.project_status||project.project_status} onChange={event=>editProgress(project.id,'project_status',event.target.value)}>
        {PROJECT_STAGES.map(stage=><option key={stage}>{stage}</option>)}
       </select>:<div className="mt-1">{project.project_status}</div>}
      </label>
      <label className="text-sm">GitHub repository link {project.can_edit_github?'(assigned developer)':''}
       {project.can_edit_github?<input type="url" placeholder="https://github.com/owner/repository" value={progressEdits[project.id]?.github_url||''} onChange={event=>editProgress(project.id,'github_url',event.target.value)}/>:
        project.github_url?<a className="mt-1 block break-all text-blue-700 underline" href={project.github_url} target="_blank" rel="noreferrer">{project.github_url}</a>:<div className="mt-1 text-slate-500">Assigned developer will add this after pushing.</div>}
      </label>
     </div>
     {(project.can_update||boss)&&<button type="button" onClick={()=>saveProgress(project)}>Save progress and GitHub link</button>}
     <section className="rounded bg-slate-50 p-3">
      <h4 className="mb-2 text-sm font-semibold">Four equal payment milestones</h4>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">{project.payment_milestones.map(milestone=><div key={milestone.id} className="rounded border border-slate-200 bg-white p-2 text-sm">
       <div>{milestone.ordinal}. {milestone.name}</div><div>₹{milestone.amount}</div><div>{milestone.status}</div>
      </div>)}</div>
     </section>
    </article>)}
   </div>}
  </div>
}

function Dashboard({boss}){
  const iso=d=>d.toLocaleDateString('en-CA'),today=iso(new Date())
  const [range,setRange]=useState([today,today]),[data,setData]=useState(),[projectNotifications,setProjectNotifications]=useState([]),[attendanceReport,setAttendanceReport]=useState(),[attendanceMsg,setAttendanceMsg]=useState(''),[notificationMsg,setNotificationMsg]=useState(''),[reportMsg,setReportMsg]=useState('')
  const [employeeFeedback,setEmployeeFeedback]=useState([]),[feedbackMsg,setFeedbackMsg]=useState('')
  useEffect(()=>{
    let active=true
    const refresh=()=>{
      api(`dashboard?start=${range[0]}&end=${range[1]}`).then(result=>{if(active)setData(result)}).catch(error=>{if(active)setNotificationMsg(error.message)})
      if(boss)api('notifications').then(result=>{if(active)setProjectNotifications(result)}).catch(error=>{if(active)setNotificationMsg(error.message)})
      if(boss)api(`attendance/report?start=${range[0]}&end=${range[1]}`).then(result=>{if(active){setAttendanceReport(result);setAttendanceMsg('')}}).catch(error=>{if(active)setAttendanceMsg(error.message)})
    }
    refresh()
    const timer=setInterval(refresh,30000)
    return ()=>{active=false;clearInterval(timer)}
  },[range,boss])
  useEffect(()=>{if(!boss)api('employee/feedback').then(setEmployeeFeedback).catch(error=>setFeedbackMsg(error.message))},[boss])
  const back=n=>{const d=new Date();d.setDate(d.getDate()-n);return iso(d)}
  const markNotificationRead=async notification=>{
    setNotificationMsg('')
    try{await api(`notifications/${notification.id}/read`,{});setProjectNotifications(current=>current.filter(item=>item.id!==notification.id))}
    catch(error){setNotificationMsg(error.message)}
  }
  const downloadReport=async()=>{
    setReportMsg('')
    try{
      const response=await fetch(apiUrl(`reports/management.xlsx?start=${range[0]}&end=${range[1]}`),{headers:{Authorization:'Bearer '+(me()?.token||'')}})
      if(!response.ok){const result=await response.json().catch(()=>({}));throw Error(result.detail||'Could not download report')}
      const url=URL.createObjectURL(await response.blob())
      const link=document.createElement('a')
      link.href=url;link.download=`csl-management-report-${range[0]}-to-${range[1]}.xlsx`;link.click()
      setTimeout(()=>URL.revokeObjectURL(url),1000)
      setReportMsg('Excel report downloaded.')
    }catch(e){setReportMsg(e.message)}
  }
  if(!data)return <p>Loading…</p>
  const sum=k=>data.rows.reduce((a,r)=>a+Number(r[k]),0),t=data.totals
  const myStats=data.rows[0]||{},periodDays=Math.max(1,Math.round((new Date(`${range[1]}T00:00:00`)-new Date(`${range[0]}T00:00:00`))/86400000)+1)
  const periodTarget=Number(myStats.daily_target||0)*periodDays
  const myCalls=Number(myStats.attempted||0)
  const myProgress=periodTarget?Math.min(100,myCalls/periodTarget*100):0
  const teamCalls=sum('attempted'),teamTarget=data.rows.reduce((total,row)=>total+Number(row.daily_target)*periodDays,0)
  const belowTarget=data.rows.filter(row=>Number(row.attempted)<Number(row.daily_target)*periodDays).length
  const cards=boss
    ?[['Employees',data.rows.length],['Team calls',teamCalls],['Call target progress',`${teamTarget?Math.round(teamCalls/teamTarget*100):0}%`],['Below target',belowTarget],['Follow-ups due',t.followups_due],['Conversions',sum('converted')],['Approved project value (all time)','₹'+Number(t.project_value_all_time)],['Verified collected (all time)','₹'+Number(t.verified_collected_all_time)],['Outstanding balance','₹'+Number(t.outstanding)],['Project value (period)','₹'+sum('revenue')],['Verified collected (period)','₹'+sum('verified_collected')]]
    :[['Calls',myCalls],['Answered',Number(myStats.answered||0)],['Unique students',Number(myStats.unique_students||0)],['Interested',Number(myStats.interested||0)],['Follow-ups due',t.followups_due],['Conversions',Number(myStats.converted||0)],['Project value','₹'+Number(myStats.revenue||0)],['Verified collected','₹'+Number(myStats.verified_collected||0)]]
  return <div className="space-y-4">
   <header className="rounded-xl bg-[#0b1f44] p-5 text-white">
    <h2 className="text-2xl font-semibold">{boss?'Team overview':'My performance'}</h2>
    <p className="mt-1 text-sm text-slate-200">{boss?'Monitor team activity, targets, and results.':'Track your calls, follow-ups, and project results.'}</p>
   </header>
    {!boss&&<section className="rounded border border-slate-200 bg-white p-4">
     <h2 className="mb-3 font-semibold">Management feedback</h2>
     {feedbackMsg&&<p role="alert" className="mb-2 text-sm text-red-700">{feedbackMsg}</p>}
     {employeeFeedback.length===0?<p className="text-sm text-slate-600">No feedback yet.</p>:<div className="space-y-3">{employeeFeedback.map(item=><article key={item.id} className="border-t border-slate-200 pt-3">
      <p className="whitespace-pre-wrap">{item.message}</p>
      <p className="mt-1 text-xs text-slate-500">{item.manager_name} · {attendanceTime(item.created_at)}</p>
     </article>)}</div>}
    </section>}
   {boss&&data.notifications?.length>0&&<div className="rounded border border-amber-300 bg-amber-50 p-3 text-amber-900">
    <div className="font-semibold">Today's call alerts</div>
    {data.notifications.map(n=><div key={n.employee} className="mt-1 text-sm">{n.message}</div>)}
   </div>}
   {boss&&projectNotifications.length>0&&<section className="rounded border border-blue-300 bg-blue-50 p-3 text-blue-950">
    <h3 className="font-semibold">Project updates</h3>
    {projectNotifications.map(notification=><div key={notification.id} className="mt-2 flex flex-wrap items-center justify-between gap-2 text-sm">
     <span>{notification.message}</span><button type="button" onClick={()=>markNotificationRead(notification)}>Dismiss</button>
    </div>)}
    {notificationMsg&&<p role="status" className="mt-2">{notificationMsg}</p>}
   </section>}
   <div className="flex flex-wrap gap-2">{[['Today',0],['Last 7 days',6],['Last 30 days',29]].map(([n,d])=><button key={n} onClick={()=>setRange([back(d),today])}>{n}</button>)}
    {[0,1].map(i=><input key={i} type="date" className="!w-auto" value={range[i]} onChange={e=>e.target.value&&setRange(range.map((v,j)=>j===i?e.target.value:v))}/>)}
    {boss&&<button type="button" onClick={downloadReport}>Download Excel report</button>}</div>
   {boss&&reportMsg&&<p role="status">{reportMsg}</p>}
   {boss&&<section className="space-y-3 rounded border border-slate-200 bg-white p-4">
    <div><h2 className="font-semibold">Employee attendance</h2><p className="text-sm text-slate-600">Login sessions, breaks, and working time for the selected dates. Active sessions refresh every 30 seconds.</p></div>
    {attendanceMsg&&<p role="alert" className="text-sm text-red-700">{attendanceMsg}</p>}
    {!attendanceMsg&&!attendanceReport?<p className="text-sm text-slate-600">Loading attendance…</p>:null}
    {attendanceReport&&attendanceReport.employees.length===0?<p className="text-sm text-slate-600">No attendance sessions for this date range.</p>:null}
    {attendanceReport?.employees.length>0&&<div className="overflow-x-auto"><table className="min-w-full text-left text-sm">
     <thead><tr>{['Employee','Sessions','Active','First login','Last logout','Elapsed','Breaks','Working'].map(name=><th key={name} className="border-b p-2">{name}</th>)}</tr></thead>
     <tbody>{attendanceReport.employees.map(employee=><tr key={employee.employee_id} className="border-b">
      <td className="p-2">{employee.employee}</td><td className="p-2">{employee.sessions}</td><td className="p-2">{employee.active_sessions}</td>
      <td className="p-2">{employee.first_login?attendanceTime(employee.first_login):'—'}</td>
      <td className="p-2">{employee.last_logout?attendanceTime(employee.last_logout):'—'}</td>
      <td className="p-2">{durationLabel(employee.elapsed_seconds)}</td><td className="p-2">{durationLabel(employee.break_seconds)}</td>
      <td className="p-2">{durationLabel(employee.working_seconds)}</td>
     </tr>)}</tbody>
    </table></div>}
    {attendanceReport?.sessions.length>0&&<div className="overflow-x-auto"><h3 className="mb-2 font-medium">Login/logout sessions</h3><table className="min-w-full text-left text-sm">
     <thead><tr>{['Employee','Login','Logout / last seen','Status','Elapsed','Breaks','Working'].map(name=><th key={name} className="border-b p-2">{name}</th>)}</tr></thead>
     <tbody>{attendanceReport.sessions.map(session=><tr key={session.session_id} className="border-b">
      <td className="p-2">{session.employee}</td><td className="p-2">{attendanceTime(session.login_at)}</td>
      <td className="p-2">{session.logout_at?attendanceTime(session.logout_at):`Active · seen ${attendanceClock(session.last_seen_at)}`}</td>
      <td className="p-2">{session.status}</td><td className="p-2">{durationLabel(session.elapsed_seconds)}</td>
      <td className="p-2">{durationLabel(session.break_seconds)}</td><td className="p-2">{durationLabel(session.working_seconds)}</td>
     </tr>)}</tbody>
    </table></div>}
    {attendanceReport&&attendanceReport.sessions.length===0&&<p className="text-sm text-slate-600">No login sessions recorded for the selected dates.</p>}
   </section>}
   <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">{cards.map(([k,v])=><div key={k} className="bg-white p-3 rounded border-t-4 border-[#c9a227]"><div className="text-sm">{k}</div><div className="text-2xl font-semibold">{v}</div></div>)}</div>
   {boss
    ?<><div className="h-64 bg-white rounded p-2"><ResponsiveContainer><BarChart data={data.rows}><XAxis dataKey="employee"/><YAxis/><Tooltip/><Bar dataKey="attempted" fill="#0b1f44"/><Bar dataKey="answered" fill="#c9a227"/></BarChart></ResponsiveContainer></div><Table rows={data.rows}/></>
    :<section className="rounded border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2"><h3 className="font-semibold">Call target progress</h3><span className="text-sm">{myCalls} / {periodTarget} calls · {myStats.daily_target||0} per day</span></div>
      <div className="mt-3 h-3 overflow-hidden rounded-full bg-slate-200"><div className="h-full rounded-full bg-[#c9a227]" style={{width:`${myProgress}%`}}/></div>
      <p className="mt-2 text-sm text-slate-600">{Number(myStats.call_target_pct||0)}% of target for the selected dates</p>
     </section>}
  </div>
}

function EmployeeManagement(){
  const [accounts,setAccounts]=useState([]),[pendingUsers,setPendingUsers]=useState([]),[accountEdits,setAccountEdits]=useState({}),[pendingEdits,setPendingEdits]=useState({})
  const [loading,setLoading]=useState(true),[message,setMessage]=useState(''),[creating,setCreating]=useState(false),[deletingId,setDeletingId]=useState(null),[feedbackEmployeeId,setFeedbackEmployeeId]=useState(null),[feedbackItems,setFeedbackItems]=useState([]),[feedbackDraft,setFeedbackDraft]=useState(''),[feedbackMessage,setFeedbackMessage]=useState('')
  const load=async()=>{
    const [users,pending]=await Promise.all([api('users'),api('users/pending')])
    setAccounts(users)
    setPendingUsers(pending)
    setAccountEdits(Object.fromEntries(users.map(account=>[account.id,{name:account.name,designation:account.designation||'',daily_target:account.daily_target||100,role:account.role}])))
    setPendingEdits(Object.fromEntries(pending.map(account=>[account.id,{name:account.name,designation:account.designation||'',daily_target:account.daily_target||100}])))
  }
  const createEmployee=async event=>{
    event.preventDefault()
    setMessage('')
    setCreating(true)
    const form=event.currentTarget
    const values=Object.fromEntries(new FormData(form))
    try{
      const created=await api('users',{
        name:values.name,
        username:values.username,
        designation:values.designation,
        daily_target:Number(values.daily_target),
        temporary_password:values.temporary_password
      })
      form.reset()
      await load()
      setMessage(`${created.name} can now sign in and must change the temporary password.`)
    }catch(error){setMessage(error.message)}
    finally{setCreating(false)}
  }
  useEffect(()=>{load().catch(error=>setMessage(error.message)).finally(()=>setLoading(false))},[])
  useEffect(()=>{
    if(feedbackEmployeeId===null){setFeedbackItems([]);return}
    let active=true
    setFeedbackMessage('')
    setFeedbackItems([])
    api(`users/${feedbackEmployeeId}/feedback`).then(items=>{if(active)setFeedbackItems(items)}).catch(error=>{if(active)setFeedbackMessage(error.message)})
    return ()=>{active=false}
  },[feedbackEmployeeId])
  const updateAccountField=(account,field,value)=>setAccountEdits(current=>({...current,[account.id]:{...current[account.id],[field]:value}}))
  const updatePendingField=(account,field,value)=>setPendingEdits(current=>({...current,[account.id]:{...current[account.id],[field]:value}}))
  const approve=async account=>{
    setMessage('')
    const edit=pendingEdits[account.id]||{name:account.name,designation:'',daily_target:100}
    if(edit.name.trim().length<2){setMessage('Name must contain at least 2 characters.');return}
    if(!window.confirm(`Approve ${account.username} as an Employee?`))return
    try{
      const approved=await api(`users/${account.id}/approve`,{name:edit.name,designation:edit.designation,daily_target:Number(edit.daily_target)})
      await load()
      setMessage(`${approved.name} approved.`)
    }catch(error){setMessage(error.message)}
  }
  const deny=async account=>{
    if(!window.confirm(`Deny ${account.username}'s employee request?`))return
    setMessage('')
    try{
      await api(`users/${account.id}/deny`,{})
      await load()
      setMessage(`${account.username}'s request was denied.`)
    }catch(error){setMessage(error.message)}
  }
  const saveAccount=async account=>{
    setMessage('')
    const edit=accountEdits[account.id]||{name:account.name,designation:account.designation||'',daily_target:account.daily_target||100,role:account.role}
    if(edit.name.trim().length<2){setMessage('Name must contain at least 2 characters.');return}
    if(edit.role!==account.role){
      const change=edit.role==='management'?'grant Management access to':'remove Management access from'
      if(!window.confirm(`This will ${change} ${account.username}. Continue?`))return
    }
    try{
      const updated=await api(`users/${account.id}`,{name:edit.name,designation:edit.designation,daily_target:Number(edit.daily_target),role:edit.role},'PATCH')
      await load()
      setMessage(`${updated.username} account updated.`)
    }catch(error){setMessage(error.message)}
  }
  const deleteAccount=async account=>{
    if(!window.confirm(`Permanently delete ${account.username} and all CRM records linked to this employee? This removes their leads and admissions, related calls, projects, payments and screenshots, attendance, shifts, feedback, and audit history. This cannot be undone.`))return
    setMessage('')
    setDeletingId(account.id)
    try{
      await api(`users/${account.id}`,undefined,'DELETE')
      await load()
      setFeedbackEmployeeId(current=>current===account.id?null:current)
      setMessage(`${account.username} and linked CRM data were permanently deleted.`)
    }catch(error){setMessage(error.message)}
    finally{setDeletingId(null)}
  }
  const addFeedback=async event=>{
    event.preventDefault()
    if(feedbackEmployeeId===null)return
    setFeedbackMessage('')
    try{
      await api(`users/${feedbackEmployeeId}/feedback`,{message:feedbackDraft})
      setFeedbackDraft('')
      setFeedbackItems(await api(`users/${feedbackEmployeeId}/feedback`))
      setFeedbackMessage('Feedback added and visible to the employee.')
    }catch(error){setFeedbackMessage(error.message)}
  }
  const toggleFeedback=employeeId=>{
    setFeedbackDraft('')
    setFeedbackEmployeeId(current=>current===employeeId?null:employeeId)
  }
  return <div className="space-y-4">
   <header className="rounded-xl bg-[#0b1f44] p-5 text-white">
    <h2 className="text-2xl font-semibold">Employee management</h2>
    <p className="mt-1 text-sm text-slate-200">Create employees directly or review signup requests, set job details and call targets, and share feedback.</p>
   </header>
   <section className="rounded border border-slate-200 bg-white p-4">
    <h3 className="mb-1 font-semibold">Create employee account</h3>
    <p className="mb-3 text-sm text-slate-600">New employees can receive future Leads and Admissions imports. Existing records keep their current assignments.</p>
    <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" onSubmit={createEmployee}>
     <label className="text-sm">Employee name<input name="name" minLength="2" maxLength="120" required/></label>
     <label className="text-sm">Username<input name="username" minLength="3" maxLength="64" autoComplete="off" required/></label>
     <label className="text-sm">Designation<input name="designation" maxLength="120"/></label>
     <label className="text-sm">Daily call target<input name="daily_target" type="number" min="1" max="1000" step="1" defaultValue="100" required/></label>
     <label className="text-sm">Temporary password<PasswordField name="temporary_password" placeholder="At least 8 characters" minLength={8}/></label>
     <div className="flex items-end"><button type="submit" disabled={creating}>{creating?'Creating…':'Create employee'}</button></div>
    </form>
   </section>
   <section className="rounded border border-slate-200 bg-white p-4">
    <h3 className="mb-3 font-semibold">Pending employee requests</h3>
    {loading?<p className="text-sm text-slate-600">Loading requests…</p>:pendingUsers.length===0?<p className="text-sm text-slate-600">No pending requests.</p>:<div className="space-y-4">{pendingUsers.map(account=>{
     const edit=pendingEdits[account.id]||{name:account.name,designation:'',daily_target:100}
     return <article key={account.id} className="border-t border-slate-200 pt-3">
      <p className="mb-2 text-sm font-medium">{account.username} · Waiting for approval</p>
      <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={event=>{event.preventDefault();approve(account)}}>
       <label className="text-sm">Employee name<input aria-label={`${account.username} pending name`} value={edit.name} minLength="2" maxLength="120" required onChange={event=>updatePendingField(account,'name',event.target.value)}/></label>
       <label className="text-sm">Designation<input aria-label={`${account.username} pending designation`} value={edit.designation} maxLength="120" onChange={event=>updatePendingField(account,'designation',event.target.value)}/></label>
       <label className="text-sm">Daily call target<input aria-label={`${account.username} pending daily target`} type="number" min="1" max="1000" step="1" value={edit.daily_target} required onChange={event=>updatePendingField(account,'daily_target',event.target.value)}/></label>
       <div className="flex items-end gap-2"><button type="submit">Approve employee</button><button type="button" onClick={()=>deny(account)}>Deny</button></div>
      </form>
     </article>
    })}</div>}
   </section>
   <section className="rounded border border-slate-200 bg-white p-4">
    <h3 className="mb-3 font-semibold">Active accounts</h3>
    {loading?<p className="text-sm text-slate-600">Loading accounts…</p>:accounts.length===0?<p className="text-sm text-slate-600">No active accounts.</p>:<div className="space-y-4">{accounts.map(account=>{
     const edit=accountEdits[account.id]||{name:account.name,designation:account.designation||'',daily_target:account.daily_target||100,role:account.role}
     const changed=edit.name!==account.name||edit.designation!==(account.designation||'')||edit.role!==account.role||(edit.role==='employee'&&Number(edit.daily_target)!==Number(account.daily_target))
     return <article key={account.id} className="space-y-3 border-t border-slate-200 pt-3">
      <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5" onSubmit={event=>{event.preventDefault();saveAccount(account)}}>
       <div className="text-sm"><span className="block font-medium">Username</span>{account.username}</div>
       <label className="text-sm">Name<input aria-label={`${account.username} name`} value={edit.name} minLength="2" maxLength="120" required onChange={event=>updateAccountField(account,'name',event.target.value)}/></label>
       <label className="text-sm">Designation<input aria-label={`${account.username} designation`} value={edit.designation} maxLength="120" onChange={event=>updateAccountField(account,'designation',event.target.value)}/></label>
       <label className="text-sm">Login role<select aria-label={`${account.username} login role`} value={edit.role} onChange={event=>updateAccountField(account,'role',event.target.value)}>
        <option value="management">Management</option><option value="employee">Employee</option>
       </select></label>
       {edit.role==='employee'&&<label className="text-sm">Calls per day<input aria-label={`${account.username} daily call target`} type="number" min="1" max="1000" step="1" value={edit.daily_target} required onChange={event=>updateAccountField(account,'daily_target',event.target.value)}/></label>}
       <div className="flex items-end gap-2">
        <button type="submit" disabled={!changed}>Save</button>
        {account.role==='employee'&&<button type="button" onClick={()=>toggleFeedback(account.id)}>Feedback</button>}
        {account.role==='employee'&&<button type="button" className="!bg-red-700" disabled={deletingId===account.id} onClick={()=>deleteAccount(account)}>{deletingId===account.id?'Deleting…':'Delete permanently'}</button>}
       </div>
      </form>
      {feedbackEmployeeId===account.id&&<section className="rounded bg-slate-50 p-3">
       <h4 className="mb-2 font-medium">Feedback for {account.name}</h4>
       {feedbackItems.length===0?<p className="text-sm text-slate-600">No feedback entries yet.</p>:<div className="mb-3 space-y-3">{feedbackItems.map(item=><article key={item.id} className="border-t border-slate-200 pt-2">
        <p className="whitespace-pre-wrap text-sm">{item.message}</p><p className="mt-1 text-xs text-slate-500">{item.manager_name} · {attendanceTime(item.created_at)}</p>
       </article>)}</div>}
       <form className="space-y-2" onSubmit={addFeedback}>
        <label className="block text-sm">Employee-visible feedback<textarea aria-label={`Feedback for ${account.username}`} value={feedbackDraft} maxLength="2000" required onChange={event=>setFeedbackDraft(event.target.value)}/></label>
        <button type="submit">Add feedback</button>
       </form>
       {feedbackMessage&&<p role="status" className="mt-2 text-sm">{feedbackMessage}</p>}
      </section>}
     </article>
    })}</div>}
    {message&&<p role="status" className="mt-3 text-sm">{message}</p>}
   </section>
  </div>
}

function ShiftCalendar({boss}){
  const dateKey=date=>`${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`
  const [month,setMonth]=useState(()=>{const date=new Date();return new Date(date.getFullYear(),date.getMonth(),1)})
  const [selectedDate,setSelectedDate]=useState(()=>dateKey(new Date()))
  const [shifts,setShifts]=useState([]),[employeeIds,setEmployeeIds]=useState([]),[startTime,setStartTime]=useState('09:00'),[endTime,setEndTime]=useState('17:00'),[message,setMessage]=useState('')
  const employees=useEmployees(boss,setMessage)
  const year=month.getFullYear(),monthIndex=month.getMonth(),monthStart=dateKey(month),monthEnd=dateKey(new Date(year,monthIndex+1,0))
  const loadShifts=()=>api(`shifts?start=${monthStart}&end=${monthEnd}`).then(setShifts)
  useEffect(()=>{
    loadShifts().catch(e=>setMessage(e.message))
    const timer=setInterval(()=>loadShifts().catch(e=>setMessage(e.message)),30000)
    return ()=>clearInterval(timer)
  },[monthStart,monthEnd])
  const offset=(new Date(year,monthIndex,1).getDay()+6)%7
  const dayCount=new Date(year,monthIndex+1,0).getDate()
  const days=Array.from({length:Math.ceil((offset+dayCount)/7)*7},(_,index)=>new Date(year,monthIndex,1-offset+index))
  const shiftTime=value=>new Date(value).toLocaleTimeString('en-IN',{hour:'numeric',minute:'2-digit',timeZone:'Asia/Kolkata'})
  const selectDate=value=>{setSelectedDate(value);const [selectedYear,selectedMonth]=value.split('-').map(Number);setMonth(new Date(selectedYear,selectedMonth-1,1))}
  const moveMonth=amount=>{const next=new Date(year,monthIndex+amount,1);setMonth(next);setSelectedDate(dateKey(next))}
  const submit=async event=>{
    event.preventDefault();setMessage('')
    const form=event.currentTarget
    try{
      await api('shifts',{employee_ids:employeeIds.map(Number),starts_at:`${selectedDate}T${startTime}`,ends_at:`${selectedDate}T${endTime}`})
      setEmployeeIds([])
      delete form.dataset.dailyRefreshDirty
      await loadShifts()
      setMessage('Shift assigned.')
    }catch(error){setMessage(error.message)}
  }
  const cancelShift=async shift=>{
    if(!window.confirm(`Cancel ${shift.employee}'s shift?`))return
    setMessage('')
    try{await api(`shifts/${shift.id}`,{},'DELETE');await loadShifts();setMessage('Shift cancelled.')}
    catch(error){setMessage(error.message)}
  }
  return <div className="space-y-4">
   <header className="rounded-xl bg-[#0b1f44] p-5 text-white">
    <h2 className="text-2xl font-semibold">Work shift calendar</h2>
    <p className="mt-1 text-sm text-slate-200">{boss?'Assign shifts to one or more employees.':'Your assigned work shifts.'} Times are shown in India Standard Time.</p>
   </header>
   {boss&&<form onSubmit={submit} className="space-y-3 rounded border border-slate-200 bg-white p-4">
    <h3 className="font-semibold">Assign a shift</h3>
    <label className="block text-sm">Work date<input type="date" value={selectedDate} onChange={event=>selectDate(event.target.value)} required/></label>
    <div className="grid gap-3 sm:grid-cols-2">
     <label className="text-sm">Start time (IST)<input type="time" value={startTime} onChange={event=>setStartTime(event.target.value)} required/></label>
     <label className="text-sm">End time (IST)<input type="time" value={endTime} onChange={event=>setEndTime(event.target.value)} required/></label>
    </div>
    <fieldset><legend className="mb-1 text-sm font-medium">Employees (select one or more)</legend>
     <div className="flex flex-wrap gap-3">{employees.map(employee=><label key={employee.id} className="flex items-center gap-1 text-sm">
      <input type="checkbox" checked={employeeIds.includes(employee.id)} onChange={event=>setEmployeeIds(current=>event.target.checked?[...current,employee.id]:current.filter(id=>id!==employee.id))}/>
      {employee.name}
     </label>)}</div>
    </fieldset>
    <button type="submit" disabled={!employeeIds.length}>Assign shift</button>
   </form>}
   <section className="rounded border border-slate-200 bg-white p-3">
    <div className="mb-3 flex items-center justify-between gap-2">
     <button type="button" onClick={()=>moveMonth(-1)}>Previous month</button>
     <h3 className="font-semibold">{month.toLocaleDateString('en-IN',{month:'long',year:'numeric'})}</h3>
     <button type="button" onClick={()=>moveMonth(1)}>Next month</button>
    </div>
    <div className="overflow-x-auto"><div className="min-w-[700px]">
     <div className="grid grid-cols-7 text-center text-sm font-medium">{['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(day=><div key={day} className="p-2">{day}</div>)}</div>
     <div className="grid grid-cols-7 border-l border-t border-slate-200">
      {days.map(date=>{
       const key=dateKey(date),inMonth=date.getMonth()===monthIndex
       const dailyShifts=shifts.filter(shift=>shift.starts_at.slice(0,10)===key)
       return <div key={key} className={`min-h-28 border-b border-r border-slate-200 p-1 ${inMonth?'bg-white':'bg-slate-50 text-slate-400'} ${selectedDate===key?'ring-2 ring-inset ring-[#c9a227]':''}`}>
        <button type="button" className="!bg-transparent !p-1 !text-[#0b1f44]" onClick={()=>selectDate(key)}>{date.getDate()}</button>
        <div className="space-y-1">{dailyShifts.map(shift=><div key={shift.id} className="rounded bg-blue-50 p-1 text-xs text-blue-900">
         <div>{shift.employee}</div><div>{shiftTime(shift.starts_at)}–{shiftTime(shift.ends_at)}</div>
         {boss&&<button type="button" className="!bg-transparent !p-0 !text-red-700 underline" onClick={()=>cancelShift(shift)}>Cancel</button>}
        </div>)}</div>
       </div>
      })}
     </div>
    </div></div>
   </section>
   <p role="status" className="text-sm">{message}</p>
  </div>
}

function App(){
  const location=useLocation(),navigate=useNavigate()
  const queryResetToken=new URLSearchParams(location.search).get('reset_token')||''
  const route=location.pathname.replace(/\/+$/,'')||'/'
  const requiredRole=route==='/admin'?'management':route==='/employees'?'employee':null
  const savedUser=queryResetToken?null:me()
  if(savedUser&&requiredRole&&savedUser.role!==requiredRole)sessionStorage.removeItem('u')
  const u=savedUser&&(!requiredRole||savedUser.role===requiredRole)?savedUser:null,[tab,setTab]=useState('dashboard'),[authMode,setAuthMode]=useState(queryResetToken?'reset':'login'),[err,setErr]=useState(''),[notice,setNotice]=useState('')
  const [resetToken,setResetToken]=useState(queryResetToken)
  const [attendance,setAttendance]=useState(null),[attendanceSessionId,setAttendanceSessionId]=useState(u?.attendance_session_id||null),[attendanceError,setAttendanceError]=useState('')
  useEffect(()=>{
   if(!u||u.must_change_password)return
   let active=true
   const refreshProfile=()=>api('me').then(profile=>{
      if(!active)return
      const current=me()
      if(current&&current.token===u.token){
       const changed=current.name!==profile.name||current.designation!==profile.designation||current.daily_target!==profile.daily_target||current.role!==profile.role
       sessionStorage.setItem('u',JSON.stringify({...current,...profile,token:current.token}))
       if(changed)window.location.reload()
      }
   }).catch(error=>console.error('Could not refresh the current user profile.',error))
   refreshProfile()
   const timer=setInterval(refreshProfile,30000)
   return ()=>{active=false;clearInterval(timer)}
  },[u?.token])
  useEffect(()=>{
   sessionStorage.removeItem('attendance_daily_refresh')
   const markDirty=event=>{
    const form=event.target instanceof Element?event.target.closest('form'):null
    if(form)form.dataset.dailyRefreshDirty='true'
   }
   const markClean=event=>{
    if(event.target instanceof HTMLFormElement)delete event.target.dataset.dailyRefreshDirty
   }
   document.addEventListener('input',markDirty,true)
   document.addEventListener('change',markDirty,true)
   document.addEventListener('reset',markClean,true)
   let timer
   const refresh=()=>{
    const dirty=[...document.forms].some(form=>form.dataset.dailyRefreshDirty==='true')
    if(dirty&&!window.confirm('The CRM is due for its daily refresh. Reload now? Unsaved form entries will be lost.')){
     timer=setTimeout(refresh,15*60*1000)
     return
    }
    sessionStorage.setItem('attendance_daily_refresh','1')
    window.location.reload()
   }
   timer=setTimeout(refresh,Math.max(0,nextKolkataMidnight()-Date.now()))
   return ()=>{
    clearTimeout(timer)
    document.removeEventListener('input',markDirty,true)
    document.removeEventListener('change',markDirty,true)
    document.removeEventListener('reset',markClean,true)
   }
  },[])
  useEffect(()=>{
   if(!u||u.must_change_password||u.role!=='employee')return
   let active=true
   const reopen=sessionStorage.getItem('attendance_reopen_required')==='1'
   api('attendance/login',{session_id:reopen?null:u.attendance_session_id||null}).then(async result=>{
    if(!active)return
    const current=me()
    if(current&&current.token===u.token){
     sessionStorage.setItem('u',JSON.stringify({...current,attendance_session_id:result.session_id}))
     sessionStorage.removeItem('attendance_reopen_required')
     setAttendanceSessionId(result.session_id)
    }
    const status=await api(`attendance/status?session_id=${result.session_id}`)
    if(active)setAttendance(status)
   }).catch(error=>{if(active)setAttendanceError(error.message)})
   return ()=>{active=false}
  },[u?.token])
  useEffect(()=>{
   if(!u||u.must_change_password||u.role!=='employee'||!attendanceSessionId)return
   const refresh=async()=>{
    try{
     await api('attendance/heartbeat',{session_id:attendanceSessionId})
     setAttendance(await api(`attendance/status?session_id=${attendanceSessionId}`))
    }catch(error){setAttendanceError(error.message)}
   }
   const timer=setInterval(refresh,30000)
   return ()=>clearInterval(timer)
  },[u?.token,attendanceSessionId])
  useEffect(()=>{
   if(!u||u.must_change_password||u.role!=='employee'||!attendanceSessionId)return
   const token=u.token
   const closeSession=()=>{
    if(sessionStorage.getItem('attendance_daily_refresh')==='1')return
    sessionStorage.setItem('attendance_reopen_required','1')
    fetch(apiUrl('attendance/logout'),{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
     body:JSON.stringify({session_id:attendanceSessionId,reason:'CRM closed'}),keepalive:true})
     .catch(error=>console.error('Could not submit automatic attendance logout.',error))
   }
   window.addEventListener('pagehide',closeSession)
   return ()=>window.removeEventListener('pagehide',closeSession)
  },[u?.token,attendanceSessionId])
  if(u?.must_change_password)return <main className="min-h-screen flex items-center justify-center px-4 py-10">
   <form className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-lg" onSubmit={async event=>{
    event.preventDefault();setErr('');setNotice('')
    const form=event.currentTarget
    const values=Object.fromEntries(new FormData(form))
    try{
     if(values.new_password!==values.confirm_password)throw Error('Passwords do not match')
     const result=await api('password/change',{current_password:values.current_password,new_password:values.new_password})
     const current=me()
     sessionStorage.setItem('u',JSON.stringify({...current,...result,attendance_session_id:null}))
     window.location.reload()
    }catch(error){setErr(error.message)}
   }}>
    <img src="/company-logo.jpeg" alt="Creator Space Lab" className="mx-auto h-32 w-auto object-contain"/>
    <div className="text-center"><h1 className="text-2xl font-semibold text-[#0b1f44]">Change temporary password</h1><p className="mt-1 text-sm text-slate-500">Choose a new password before continuing to the CRM.</p></div>
    <PasswordField name="current_password" placeholder="Temporary password"/>
    <PasswordField name="new_password" placeholder="New password (at least 8 characters)" minLength={8}/>
    <PasswordField name="confirm_password" placeholder="Confirm new password" minLength={8}/>
    <button className="w-full">Save new password</button>
    <button type="button" className="w-full !bg-transparent !text-[#0b1f44]" onClick={()=>{sessionStorage.clear();window.location.reload()}}>Sign out</button>
    <p role="alert" className="text-sm text-red-600">{err}</p>
   </form>
  </main>
  if(!u)return <main className="min-h-screen flex items-center justify-center px-4 py-10">
   <form className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-lg" onSubmit={async e=>{
    e.preventDefault();setErr('');setNotice('')
    const form=e.currentTarget
    try{
     const values=Object.fromEntries(new FormData(form))
     if(authMode==='forgot'){
      const result=await api('password/forgot',{username:values.username,email:values.email})
      form.reset();setNotice(result.message);return
     }
     if(authMode==='reset'){
      if(values.password!==values.confirm_password)throw Error('Passwords do not match')
      await api('password/reset',{token:resetToken,password:values.password})
      form.reset()
      navigate(location.pathname,{replace:true})
      setResetToken('');setAuthMode('login');setNotice('Password reset. Sign in with your new password.');return
     }
     if(authMode==='signup'){
      const result=await api('signup',values)
      form.reset();setNotice(result.message);setAuthMode('login');return
     }
     const loggedIn=await api('login',{username:values.username,password:values.password})
     if(requiredRole&&loggedIn.role!==requiredRole)throw Error(requiredRole==='management'?'Use an admin account at /admin.':'Use an employee account at /employees.')
     form.reset()
     sessionStorage.removeItem('attendance_reopen_required')
     sessionStorage.setItem('u',JSON.stringify(loggedIn))
     navigate(requiredRole?route:loggedIn.role==='management'?'/admin':'/employees',{replace:true})
    }catch(x){setErr(x.message)}
   }}>
    <img src="/company-logo.jpeg" alt="Creator Space Lab" className="mx-auto h-32 w-auto object-contain"/>
    <div className="text-center"><h1 className="text-2xl font-semibold text-[#0b1f44]">{authMode==='login'?(requiredRole==='management'?'Management sign in':requiredRole==='employee'?'Employee sign in':'Welcome back'):authMode==='signup'?'Create account':authMode==='forgot'?'Reset admin password':'Choose a new password'}</h1><p className="mt-1 text-sm text-slate-500">Creator Space Lab CRM</p></div>
    {authMode==='signup'&&(!requiredRole||requiredRole==='employee')&&<input name="name" placeholder="Full name" minLength={2} required/>}
    {(authMode==='login'||authMode==='signup')&&<><input name="username" placeholder="Username" minLength={3} required/><PasswordField name="password" placeholder="Password" minLength={8}/></>}
    {authMode==='forgot'&&<><input name="username" placeholder="Admin username" required/><input name="email" type="email" placeholder="Admin recovery email" required/></>}
    {authMode==='reset'&&<><PasswordField name="password" placeholder="New password (at least 8 characters)" minLength={8}/><PasswordField name="confirm_password" placeholder="Confirm new password" minLength={8}/></>}
    <button className="w-full">{authMode==='login'?'Sign in':authMode==='signup'?'Create employee account':authMode==='forgot'?'Send reset link':'Update password'}</button>
    {authMode==='login'&&<>{(!requiredRole||requiredRole==='management')&&<button type="button" className="w-full !bg-transparent !text-[#0b1f44]" onClick={()=>{setErr('');setNotice('');setAuthMode('forgot')}}>Forgot admin password?</button>}{(!requiredRole||requiredRole==='employee')&&<button type="button" className="w-full !bg-transparent !text-[#0b1f44]" onClick={()=>{setErr('');setNotice('');setAuthMode('signup')}}>Don't have an account? Sign up</button>}</>}
    {authMode!=='login'&&<button type="button" className="w-full !bg-transparent !text-[#0b1f44]" onClick={()=>{setErr('');setNotice('');setAuthMode('login')}}>Back to sign in</button>}
    <p role="alert" className="text-sm text-red-600">{err}</p>
    <p role="status" className="text-sm text-green-700">{notice}</p>
   </form>
  </main>
  const boss=u.role==='management'
  return <div className="md:flex min-h-screen">
   <nav className="bg-[#0b1f44] p-3 flex md:flex-col gap-1 overflow-x-auto md:w-52 shrink-0"><img src="/company-logo.jpeg" alt="Creator Space Lab" className="mb-2 h-24 w-full object-contain bg-white rounded"/>
    {['dashboard',...(boss?['employees']:[]),'calendar','leads','admissions','calls','projects','payments'].map(n=><button key={n} onClick={()=>setTab(n)} className={tab===n?'!bg-[#c9a227] !text-[#0b1f44] text-left':'text-left'}>{label(n)}</button>)}
    {!boss&&attendance&&<div className="mt-2 rounded bg-white/10 p-2 text-xs text-white">
     <div>{attendance.on_break?'Currently on break':'At work'}</div>
     <div>Signed in: {attendanceClock(attendance.login_at)}</div>
     <div>Break time: {durationLabel(attendance.break_seconds)}</div>
     <div>Working time: {durationLabel(attendance.working_seconds)}</div>
     <button className="mt-2 w-full !bg-[#c9a227] !text-[#0b1f44]" onClick={async()=>{
      try{
       await api(attendance.on_break?'attendance/break/end':'attendance/break/start',{session_id:attendanceSessionId})
       setAttendance(await api(`attendance/status?session_id=${attendanceSessionId}`))
       setAttendanceError('')
      }catch(error){setAttendanceError(error.message)}
     }}>{attendance.on_break?'End break':'Take a break'}</button>
    </div>}
    {!boss&&attendanceError&&<p role="alert" className="rounded bg-red-100 p-2 text-xs text-red-900">{attendanceError}</p>}
    <button className="md:mt-auto" onClick={async()=>{
     try{
      if(!boss){
       if(!attendanceSessionId)throw Error('Attendance tracking is still starting. Try again in a moment.')
       await api('attendance/logout',{session_id:attendanceSessionId,reason:'Sign out'})
      }
      sessionStorage.clear();window.location.reload()
     }catch(error){setAttendanceError(error.message)}
    }}>Sign out</button></nav>
   <main className="flex-1 min-w-0 p-4 space-y-4"><h1 className="text-xl font-semibold">{tab==='dashboard'?(boss?'Management dashboard':'Employee dashboard'):label(tab)} · {u.name}</h1>{tab==='dashboard'?<Dashboard boss={boss}/>:tab==='employees'&&boss?<EmployeeManagement/>:tab==='calendar'?<ShiftCalendar boss={boss}/>:tab==='admissions'?<Admissions boss={boss}/>:tab==='projects'?<Projects boss={boss}/>:<Records key={tab} kind={tab} boss={boss}/>}</main></div>
}
createRoot(document.getElementById('root')).render(
 <BrowserRouter>
  <Routes>
   <Route path="/" element={<App/>}/>
   <Route path="/admin" element={<App/>}/>
   <Route path="/employees" element={<App/>}/>
   <Route path="*" element={<Navigate to="/" replace/>}/>
  </Routes>
 </BrowserRouter>
)
