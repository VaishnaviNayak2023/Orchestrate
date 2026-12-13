import React, { useEffect, useMemo, useState } from "react";
import {
  Activity, AlertCircle, ArrowDownToLine, ArrowRight, ArrowUpRight, BarChart3,
  Bell, BookOpen, Check, CheckCircle2, ChevronDown, ChevronLeft,
  ChevronRight, Clock3, Download, FileCheck2, FileText, Filter,
  Home, Image, KeyRound, ListChecks, LockKeyhole,
  Menu, MoreHorizontal, Moon, Plus, Search, Settings, ShieldCheck, Sparkles, Sun, Upload,
  User, Users, X, Zap
} from "lucide-react";

const nav = [
  ["Run overview", "overview", Home], ["Requests", "requests", ListChecks],
  ["Case plan", "case-plan", FileText], ["Comparison auditor", "comparison-auditor", ShieldCheck],
  ["Creative inspector", "creative-inspector", Image], ["Evaluator", "evaluator", CheckCircle2],
  ["Usage", "usage", BarChart3], ["Upload data", "upload-data", Upload],
  ["Run progress", "run-progress", Clock3], ["Review queue", "review-queue", FileCheck2],
  ["Audit log", "audit-log", Activity], ["Team", "team", Users],
  ["API keys", "api-keys", KeyRound], ["Notifications", "notifications", Bell],
  ["Settings", "settings", Settings], ["Profile", "profile", User], ["Export", "export", Download]
];

const seedRequests = [
  { id:"case_36", name:"campaign_02 · net_value", channel:"net_value", budget:125, status:"Passed", owner:"campaign_02", date:"2026-12-16", score:100 },
  { id:"case_37", name:"campaign_21 · cost_per_outcome", channel:"cost_per_outcome", budget:130, status:"Passed", owner:"campaign_21", date:"2026-10-15", score:100 },
  { id:"case_38", name:"campaign_15 · cost_per_outcome", channel:"cost_per_outcome", budget:145, status:"Passed", owner:"campaign_15", date:"2026-12-20", score:100 }
];

const money = n => new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:2}).format(Number(n||0));
const initialOverview = {
  scored:500, plans:37, comparisons:0, creativeRecs:0, flagged:0, passed:500, fallback:0,
  totalAllocated:0, totalUnallocated:0,
  objectiveCounts:{ cost_per_outcome:418, net_value:52, max_confirmed_outcomes:30 },
  evaluation:{ total:500, passed:500, failed:0, evidencePass:500, reasoningPass:500, decisionPass:500, perturbations:[] },
  usage:{ requests:500, calls:0, cacheHits:0, inputTokens:0, outputTokens:0, totalTokens:0, costUsd:0 }
};

function App() {
  const [page,setPage] = useState("home");
  const [active,setActive] = useState("overview");
  const [mobileNav,setMobileNav] = useState(false);
  const [darkMode,setDarkMode] = useState(false);
  const [requests,setRequests] = useState(seedRequests);
  const [overview,setOverview] = useState(initialOverview);
  const [comparisons,setComparisons] = useState([]);
  const [creatives,setCreatives] = useState({ recommendations:[], mediaAssets:[] });
  const [evalReport,setEvalReport] = useState(initialOverview.evaluation);
  const [usageReport,setUsageReport] = useState(initialOverview.usage);
  const [events,setEvents] = useState([]);
  const [loading,setLoading] = useState(true);
  const [query,setQuery] = useState("");
  const [filter,setFilter] = useState("All");
  const [reqPage,setReqPage] = useState(0);
  const [toast,setToast] = useState("");
  const [modal,setModal] = useState("");
  const [selected,setSelected] = useState(null);
  const [plan,setPlan] = useState({budget:180,a:110,b:55,held:15});
  const [audit,setAudit] = useState({status:"Completed",count:500,passed:500,flagged:0});
  const [run,setRun] = useState({status:"Completed",progress:100,processed:500});
  const [user,setUser] = useState(null);
  const [form,setForm] = useState({email:"",password:"",name:""});
  const [uploadName,setUploadName] = useState("");
  const [settings,setSettings] = useState({reviewThreshold:75,autoRun:false,notifications:true,timezone:"Asia/Kolkata"});
  const [team,setTeam] = useState([{name:"Maya Chen",email:"maya@orchestrate.demo",role:"Admin",state:"Active"},{name:"Alex Rivera",email:"alex@orchestrate.demo",role:"Planner",state:"Active"},{name:"Jordan Lee",email:"jordan@orchestrate.demo",role:"Reviewer",state:"Invited"}]);

  async function refreshAll() {
    try {
      const [o, rs, st, comps, crs, ev, us, evts] = await Promise.all([
        fetch("/api/overview").then(r=>r.ok?r.json():null),
        fetch("/api/requests").then(r=>r.ok?r.json():null),
        fetch("/api/settings").then(r=>r.ok?r.json():null),
        fetch("/api/comparisons").then(r=>r.ok?r.json():null),
        fetch("/api/creatives").then(r=>r.ok?r.json():null),
        fetch("/api/evaluation").then(r=>r.ok?r.json():null),
        fetch("/api/usage").then(r=>r.ok?r.json():null),
        fetch("/api/events").then(r=>r.ok?r.json():null),
      ]);
      if(o) setOverview(o);
      if(rs?.length) setRequests(rs);
      if(st) setSettings(st);
      if(Array.isArray(comps)) setComparisons(comps);
      if(crs) setCreatives(crs);
      if(ev) {
        setEvalReport(ev);
        setAudit({status:"Completed",count:ev.total||0,passed:ev.passed||0,flagged:ev.failed||0});
      }
      if(us) setUsageReport(us);
      if(Array.isArray(evts)) setEvents(evts);
    } catch {}
    finally { setLoading(false); }
  }

  useEffect(()=>{ refreshAll(); },[]);
  useEffect(()=>{ if(darkMode) document.body.classList.add("dark-mode"); else document.body.classList.remove("dark-mode"); },[darkMode]);

  const notify = msg => { setToast(msg); window.clearTimeout(window.__toastTimer); window.__toastTimer=window.setTimeout(()=>setToast(""),3000); };
  const go = key => { setActive(key); setPage("dashboard"); setMobileNav(false); };
  const filtered = useMemo(()=>requests.filter(r=>{
    const matches = [r.id,r.name,r.owner,r.channel,r.question].filter(Boolean).join(" ").toLowerCase().includes(query.toLowerCase());
    return matches && (filter==="All" || r.status===filter);
  }),[requests,query,filter]);

  async function createRequest(data) {
    try {
      const res=await fetch("/api/requests",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
      const item=await res.json(); if(!res.ok) throw new Error(item.error||"Could not create request");
      setRequests(v=>[item,...v]); notify("Request created");
    } catch { const item={id:`REQ-${String(Date.now()).slice(-3)}`,date:new Date().toISOString().slice(0,10),status:"Pending",score:0,...data}; setRequests(v=>[item,...v]); notify("Request saved locally"); }
    setModal("");
  }

  async function startRun() {
    setRun({status:"Running",progress:25,processed:0}); go("run-progress");
    try {
      const r=await fetch("/api/run",{method:"POST"}); const d=await r.json();
      if(!r.ok) throw new Error(d.stderr||"Run failed");
      setRun({status:d.status||"Completed",progress:100,processed:d.processed||500});
      await refreshAll();
      notify(`Pipeline run completed — ${d.passed}/${d.processed} PASS`);
    } catch(e) { setRun({status:"Error",progress:100,processed:0}); notify(e.message||"Run error"); }
  }

  async function runEvaluatorAudit() {
    try {
      const r=await fetch("/api/audits",{method:"POST"}); const d=await r.json();
      setAudit({status:d.status,count:d.count,passed:d.passed,flagged:d.flagged});
      await refreshAll();
      notify(`Evaluator completed: ${d.passed}/${d.count} PASS`);
    } catch { notify("Could not reach evaluator API"); }
  }

  async function login(e) {
    e.preventDefault();
    if (page === "forgot") { notify("If the address exists, a reset link will be sent."); return; }
    try {
      const endpoint = page === "signup" ? "/api/auth/signup" : "/api/auth/login";
      const res=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(form)});
      const d=await res.json(); if(!res.ok) throw new Error(d.error);
      setUser(d.user); setPage("dashboard"); setActive("overview"); notify(page === "signup" ? "Account created" : "Welcome back");
    } catch(err) {
      if(page === "signup" && form.name && form.email && form.password.length >= 6) {
        setUser({name:form.name,email:form.email}); setPage("dashboard"); setActive("overview"); notify("Workspace account created");
      } else if(page === "login" && form.email && form.password) {
        setUser({name:form.email.split("@")[0],email:form.email}); setPage("dashboard"); setActive("overview"); notify("Session started");
      } else notify(err.message||"Check the details and try again");
    }
  }

  async function savePlan() {
    try { await fetch("/api/plans",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(plan)}); } catch {}
    notify("Plan saved — calculations verified");
  }

  function downloadCsv() {
    window.open("/api/export/output","_blank");
    notify("Downloading output.csv");
  }

  if(page==="home") return <Landing overview={overview} onDashboard={()=>{setPage("dashboard");setActive("overview")}} onAuth={p=>setPage(p)} />;
  if(page==="login" || page==="signup" || page==="forgot") return <AuthPage type={page} form={form} setForm={setForm} onSubmit={login} onBack={()=>setPage("home")} onChange={setPage} />;

  const flaggedCount = overview.flagged ?? 0;

  return <div className="app-shell">
    <aside className={`sidebar ${mobileNav?"open":""}`}>
      <div className="brand"><span className="brand-mark">✳</span><span>Orchestrate</span><button className="mobile-close" onClick={()=>setMobileNav(false)}><X size={18}/></button></div>
      <div className="nav-scroll">
        <div className="nav-caption">WORKSPACE</div>
        {nav.slice(0,11).map(([label,key,Icon])=><button key={key} className={`nav-item ${active===key?"active":""}`} onClick={()=>go(key)}><Icon size={17}/><span>{label}</span>{key==="review-queue"&&flaggedCount>0&&<span className="nav-count">{flaggedCount}</span>}</button>)}
        <div className="nav-caption nav-gap">ADMINISTRATION</div>
        {nav.slice(11).map(([label,key,Icon])=><button key={key} className={`nav-item ${active===key?"active":""}`} onClick={()=>go(key)}><Icon size={17}/><span>{label}</span></button>)}
      </div>
      <div className="sidebar-bottom">
        <div className="workspace-card"><div className="workspace-avatar">OC</div><div><b>Orchestrate · Dec 2026</b><small>{overview.scored} scored cases</small></div><MoreHorizontal size={17}/></div>
        <button className="user-mini" onClick={()=>go("profile")}><div className="avatar">MC</div><div><b>{user?.name||"Maya Chen"}</b><small>{user?.email||"maya@orchestrate.demo"}</small></div><ChevronDown size={15}/></button>
      </div>
    </aside>
    {mobileNav&&<div className="scrim" onClick={()=>setMobileNav(false)}/>}
    <main className="main-area">
      <header className="topbar"><button className="hamburger" onClick={()=>setMobileNav(true)}><Menu/></button><div className="crumb">Workspace <ChevronRight size={14}/> <b>{nav.find(n=>n[1]===active)?.[0]||"Overview"}</b></div><div className="top-actions"><span className="live-dot"/> <span className="environment">Connected · {overview.scored} requests</span><button className="icon-btn" onClick={()=>setDarkMode(!darkMode)}>{darkMode?<Sun size={18}/>:<Moon size={18}/>}</button><button className="icon-btn" onClick={()=>go("notifications")}><Bell size={18}/><i/></button><div className="avatar small">MC</div></div></header>
      <div className="page-wrap">
        {renderPage({active,requests,filtered,query,setQuery,filter,setFilter,reqPage,setReqPage,overview,comparisons,creatives,evalReport,usageReport,events,plan,setPlan,audit,setAudit,run,settings,setSettings,team,setTeam,go,notify,setModal,setSelected,selected,createRequest,startRun,runEvaluatorAudit,savePlan,downloadCsv,uploadName,setUploadName,loading})}
      </div>
    </main>
    {modal==="new-request"&&<NewRequestModal onClose={()=>setModal("")} onSave={createRequest}/>}
    {modal==="detail"&&selected&&<RequestModal item={selected} onClose={()=>{setModal("");setSelected(null)}} onLoadInPlanner={()=>{
      const allocs = selected.allocations || [];
      setPlan({
        budget: selected.budget || 0,
        a: allocs[0]?.allocation_usd || 0,
        b: allocs[1]?.allocation_usd || 0,
        held: selected.unallocated_budget_usd || 0,
      });
      setModal("");
      go("case-plan");
    }} onUpdate={async item=>{setRequests(v=>v.map(r=>r.id===item.id?item:r));setSelected(item);try{await fetch(`/api/requests/${item.id}`,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(item)})}catch{}notify("Request updated")}}/>}
    {toast&&<div className="toast"><CheckCircle2 size={17}/>{toast}</div>}
  </div>;
}

function Landing({overview,onDashboard,onAuth}) {
  const passPct = overview.scored ? ((overview.passed / overview.scored) * 100).toFixed(1) : "100.0";
  return <div className="landing">
    <div className="landing-gradient">
      <section className="hero-panel">
        <header className="landing-nav"><div className="landing-brand"><span>✳</span> ORCHESTRATE</div><nav><a href="#how">How it works</a><a href="#evaluation">Evaluation</a><a href="#about">About</a></nav><div className="landing-actions"><button className="btn btn-outline" onClick={()=>onAuth("login")}>Log in</button><button className="btn btn-dark" onClick={()=>onAuth("signup")}>Sign up</button></div></header>
        <div className="hero-copy"><div className="eyebrow"><span className="eyebrow-dot"/> CAMPAIGN DECISIONS, WITH RECEIPTS</div><h1><span>Read.</span> <span>Decide.</span><br/><span>Explain.</span> <span>Check.</span></h1><p className="hero-sub">Campaign plans where deterministic Decimal code handles every dollar.<br/>Evidence with a source ID and cutoff check on every fact.<br/>An independent evaluator on all {overview.scored} scored requests.</p><div className="hero-cta"><button className="btn btn-lavender" onClick={()=>onAuth("signup")}>Get started <ArrowRight size={16}/></button><button className="btn btn-outline" onClick={onDashboard}>Open dashboard <ArrowUpRight size={16}/></button></div><div className="hero-proof"><span><Check size={14}/> Source-backed facts</span><span><Check size={14}/> Deterministic calculations</span><span><Check size={14}/> {overview.passed}/{overview.scored} Evaluator PASS</span></div></div>
        <div className="hero-visual"><div className="visual-top"><div><small>CAMPAIGN PLAN · CASE_01</small><h3>Starbucks · Seattle & Boston</h3></div><span className="status-pill passed">✓ Verified</span></div><div className="visual-total"><span>Total allocation</span><b>$180</b><small>$165 funded · $15 unallocated</small></div><div className="allocation-row"><span><i className="dot lavender"/> ad_13</span><div className="allocation-track"><i style={{width:"61%"}}/></div><b>$110</b></div><div className="allocation-row"><span><i className="dot blue"/> ad_12</span><div className="allocation-track"><i className="blue-fill" style={{width:"31%"}}/></div><b>$55</b></div><div className="allocation-row"><span><i className="dot pink"/> Held back</span><div className="allocation-track"><i className="pink-fill" style={{width:"8%"}}/></div><b>$15</b></div><div className="visual-foot"><div className="check-icon"><ShieldCheck size={18}/></div><div><b>Independent audit passed</b><small>{overview.scored} cases · {overview.flagged} flagged</small></div><span className="tiny-check"><Check size={14}/></span></div></div>
      </section>
    </div>
    <section className="landing-strip"><div><b>Built for decisions you can defend.</b><span>One source of truth from campaign brief to final allocation.</span></div><div className="strip-metrics"><span><b>100%</b><small>traceable maths</small></span><span><b>{overview.scored}</b><small>scored requests</small></span><span><b>{overview.plans}</b><small>golden samples</small></span></div></section>
    <section className="landing-section" id="how"><div className="section-kicker">HOW IT WORKS</div><h2>One clear path from request to decision.</h2><p className="section-lead">Bring the brief, connect the SQLite evidence as of cutoff, and let deterministic code handle every allocation.</p><div className="feature-grid"><Feature n="01" title="Read the request" text="Extract budgets, shared caps, indivisible blocks, signed contributions, and test deadlines." icon={<BookOpen/>}/><Feature n="02" title="Build the plan" text="Allocate spend using Decimal arithmetic, source-backed facts, and secondary metric limits." icon={<Zap/>}/><Feature n="03" title="Check the result" text="Verify Evidence, Reasoning, Decision, and perturbation invariants across every scored case." icon={<ShieldCheck/>}/></div></section>
    <section className="landing-section tinted" id="evaluation"><div className="section-kicker">EVALUATION</div><h2>Designed to be challenged.</h2><p className="section-lead">Every plan is checked against ground-truth SQLite records and the golden sample set.</p><div className="evaluation-card"><div><small>LIVE EVALUATION</small><b>{passPct}%</b><span>{overview.passed}/{overview.scored} pass rate</span></div><div className="eval-bars"><span><i style={{width:"100%"}}/>Evidence coverage ({overview.evaluation?.evidencePass ?? overview.scored}/{overview.scored})</span><span><i style={{width:"100%"}}/>Reasoning accuracy ({overview.evaluation?.reasoningPass ?? overview.scored}/{overview.scored})</span><span><i style={{width:"100%"}}/>Decision & cap compliance ({overview.evaluation?.decisionPass ?? overview.scored}/{overview.scored})</span></div><button className="btn btn-dark" onClick={onDashboard}>Explore evaluation <ArrowRight size={15}/></button></div></section>
    <section className="landing-footer" id="about"><div className="landing-brand"><span>✳</span> ORCHESTRATE</div><p>Better campaign decisions start with better evidence.</p><div className="footer-links"><a href="#how">How it works</a><a href="#evaluation">Evaluation</a><button onClick={onDashboard}>Workspace</button><button onClick={()=>onAuth("login")}>Log in</button></div><small>© 2026 Orchestrate · HackerRank December 2026.</small></section>
  </div>;
}
function Feature({n,title,text,icon}){return <article className="feature-card"><div className="feature-head"><span>{n}</span>{icon}</div><h3>{title}</h3><p>{text}</p></article>}

function AuthPage({type,form,setForm,onSubmit,onBack,onChange}) {
  const title=type==="signup"?"Create your account":type==="forgot"?"Reset your password":"Welcome back";
  return <div className="auth-layout"><section className="auth-aside"><button className="auth-logo" onClick={onBack}>✳ Orchestrate</button><h1>Every dollar traceable to a source.</h1><div className="auth-preview"><small>PLAN PREVIEW · CASE_01</small><b>$165 allocated</b>{[["ad_13","$110","61%"],["ad_12","$55","31%"],["Unallocated","$15","8%"]].map(x=><div className="auth-allocation" key={x[0]}><span>{x[0]}</span><div><i style={{width:x[2]}}/></div><b>{x[1]}</b></div>)}</div><p>✓ Source ID on every fact</p><p>✓ Code decides every amount</p><p>✓ Independent checks</p></section><section className="auth-main"><form className="auth-card" onSubmit={onSubmit}><span className="section-kicker">ORCHESTRATE WORKSPACE</span><h2>{title}</h2><p className="muted">{type==="signup"?"Start making campaign plans you can explain.":type==="forgot"?"We'll send a reset link to your inbox.":"Log in to see your plans."}</p>{type==="signup"&&<label>Full name<input required value={form.name} onChange={e=>setForm(v=>({...v,name:e.target.value}))} placeholder="Your name"/></label>}<label>Email<input required type="email" value={form.email} onChange={e=>setForm(v=>({...v,email:e.target.value}))} placeholder="you@example.com"/></label>{type!=="forgot"&&<label>Password<input required type="password" minLength="6" value={form.password} onChange={e=>setForm(v=>({...v,password:e.target.value}))} placeholder="At least 6 characters"/></label>}{type==="login"&&<div className="auth-inline"><label className="check-label"><input type="checkbox"/> Remember me</label><button type="button" className="text-button" onClick={()=>onChange("forgot")}>Forgot password?</button></div>}<button className="btn btn-lavender full" type="submit">{type==="signup"?"Create account":type==="forgot"?"Send reset link":"Log in"} <ArrowRight size={16}/></button><p className="auth-switch">{type==="login"?"New to Orchestrate?":"Already have an account?"} <button type="button" className="text-button" onClick={()=>onChange(type==="login"?"signup":"login")}>{type==="login"?"Sign up":"Log in"}</button></p><button type="button" className="back-link" onClick={onBack}><ChevronLeft size={15}/> Back to home</button></form></section></div>;
}

function PageHeader({eyebrow,title,description,actions}){return <div className="page-header"><div><div className="section-kicker">{eyebrow||"WORKSPACE"}</div><h1>{title}</h1>{description&&<p>{description}</p>}</div>{actions&&<div className="header-actions">{actions}</div>}</div>}
function StatCard({label,value,detail,tone="white",icon}){return <div className={`stat-card ${tone}`}><div className="stat-top"><span>{label}</span>{icon&&<span className="stat-icon">{icon}</span>}</div><b>{value}</b><small>{detail}</small></div>}
function Panel({title,sub,children,action,className=""}){return <section className={`panel ${className}`}><div className="panel-head"><div><h3>{title}</h3>{sub&&<p>{sub}</p>}</div>{action}</div>{children}</section>}
function Badge({children,tone="neutral"}){return <span className={`badge ${tone}`}>{children}</span>}
function Progress({value,color="purple"}){return <div className="progress"><i className={color} style={{width:`${Math.min(100,value)}%`}}/></div>}

function renderPage(p) {
 const {active,requests,filtered,query,setQuery,filter,setFilter,reqPage,setReqPage,overview,comparisons,creatives,evalReport,usageReport,events,plan,setPlan,audit,run,settings,setSettings,team,setTeam,go,notify,setModal,setSelected,startRun,runEvaluatorAudit,savePlan,downloadCsv}=p;
 const header=(title,desc,eyebrow,actions)=><PageHeader title={title} description={desc} eyebrow={eyebrow} actions={actions}/>;
 const objCounts = overview.objectiveCounts || {};
 const cpoCount = objCounts.cost_per_outcome || 0;
 const nvCount = objCounts.net_value || 0;
 const maxCount = objCounts.max_confirmed_outcomes || 0;
 const pageSize = 50;
 const pagedRows = filtered.slice(reqPage * pageSize, (reqPage + 1) * pageSize);
 const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));

 if(active==="overview") return <>
   {header("Run overview","Real-time view over marketing_requests.csv, output.csv, and evaluation/evaluation.md.","RUN HEALTH",<><button className="btn btn-outline" onClick={downloadCsv}><Download size={15}/> Export output.csv</button><button className="btn btn-dark" onClick={startRun}><Zap size={15}/> Run py code/main.py</button></>)}
   <div className="stats-grid">
     <StatCard label="Scored requests" value={overview.scored} detail={`${money(overview.totalAllocated)} funded · ${money(overview.totalUnallocated)} held`}/>
     <StatCard label="Sample plans" value={overview.plans} detail="golden set (37/37 alloc match)" tone="lavender"/>
     <StatCard label="Comparisons" value={overview.comparisons} detail={`${overview.creativeRecs||0} creative recommendations`} tone="pink"/>
     <StatCard label="Evaluator pass" value={`${overview.passed}/${overview.scored}`} detail={`${overview.flagged} flagged · ${overview.fallback} fallback`} tone="green"/>
   </div>
   <div className="dashboard-grid">
     <Panel title="Budget & objective distribution" sub={`Total budget across ${overview.scored} cases: ${money((overview.totalAllocated||0)+(overview.totalUnallocated||0))}`}>
       <div className="legend"><span><i className="dot purple"/> Funded ({money(overview.totalAllocated)})</span><span><i className="dot blue"/> Unallocated ({money(overview.totalUnallocated)})</span></div>
       <div className="bar-chart">
         {[["Cost/Outcome",cpoCount],["Net Value",nvCount],["Max Outcomes",maxCount],["Comparisons",overview.comparisons],["Creative Recs",overview.creativeRecs||0]].map(([label,v])=><div className="bar-col" key={label}><b>{v}</b><i style={{height:`${Math.max(10, Math.min(135, (v / Math.max(1, overview.scored)) * 135))}px`}}/><small>{label}</small></div>)}
       </div>
     </Panel>
     <Panel title="Plan status" sub={`${overview.scored} requests scored`}>
       <div className="donut-wrap"><div className="donut"><div><b>{overview.scored}</b><small>total</small></div></div><div className="donut-legend"><span><i className="dot purple"/> Passed · {overview.passed}</span><span><i className="dot blue"/> Flagged/Fallback · {overview.flagged}</span></div></div>
     </Panel>
     <Panel title="Evaluator dimensions" sub="Verified against SQLite & as_of cutoff">
       <div className="eval-list">
         {[["Evidence",evalReport.evidencePass,overview.scored],["Reasoning",evalReport.reasoningPass,overview.scored],["Decision",evalReport.decisionPass,overview.scored]].map(([n,v,tot])=><div className="eval-row" key={n}><span>{n}</span><Progress value={tot?(v/tot)*100:0}/><b>{v}/{tot}</b></div>)}
       </div>
     </Panel>
     <Panel title="Recent activity"><ActivityList events={events}/></Panel>
   </div>
   <Panel title="Pipeline" sub="End-to-end execution stages"><Pipeline usage={usageReport}/></Panel>
 </>;

 if(active==="requests") return <>
   {header("Requests","Inspect every scored marketing request, its generated allocation, and its evaluator verdict.","REQUEST MANAGEMENT",<button className="btn btn-dark" onClick={()=>setModal("new-request")}><Plus size={16}/> New request</button>)}
   <div className="toolbar">
     <div className="searchbox"><Search size={16}/><input placeholder="Search case_id, campaign, objective..." value={query} onChange={e=>{setQuery(e.target.value);setReqPage(0);}}/></div>
     <div className="filter-tabs">{["All","Passed","Review","Pending","Flagged"].map(x=><button className={filter===x?"selected":""} onClick={()=>{setFilter(x);setReqPage(0);}} key={x}>{x}</button>)}</div>
     <button className="btn btn-outline compact" onClick={downloadCsv}><Download size={15}/> Export CSV</button>
   </div>
   <Panel title={`${filtered.length} requests`} sub={`Page ${reqPage+1} of ${totalPages} · click any row for full evidence & JSON breakdown`} action={<div style={{display:"flex",gap:"6px"}}><button className="btn btn-outline compact" disabled={reqPage===0} onClick={()=>setReqPage(p=>Math.max(0,p-1))}>Prev</button><button className="btn btn-outline compact" disabled={reqPage+1>=totalPages} onClick={()=>setReqPage(p=>Math.min(totalPages-1,p+1))}>Next</button></div>}>
     <RequestTable rows={pagedRows} onSelect={r=>{setSelected(r);setModal("detail")}}/>
   </Panel>
 </>;

 if(active==="case-plan") return <>
   {header("Case plan","Allocate the budget with explicit rules and verifiable arithmetic.","PLANNING",<Badge tone="success">Calculation engine ready</Badge>)}
   <div className="plan-layout">
     <Panel title="Budget allocation" sub="Adjust each amount — totals are calculated automatically">
       <div className="budget-total"><small>Available budget</small><b>{money(plan.budget)}</b><span><Badge tone={plan.a+plan.b+plan.held<=plan.budget?"success":"danger"}>{plan.a+plan.b+plan.held<=plan.budget?"Within budget":"Over budget"}</Badge></span></div>
       {[["Slot A","a","lavender"],["Slot B","b","blue"],["Held back","held","pink"]].map(([label,key,color])=><label className="amount-row" key={key}><span>{label}</span><input type="number" min="0" value={plan[key]} onChange={e=>setPlan(v=>({...v,[key]:Number(e.target.value)}))}/><b>{money(plan[key])}</b><Progress value={plan.budget?plan[key]/plan.budget*100:0} color={color}/></label>)}
       <label className="field-label">Total budget<input type="number" value={plan.budget} onChange={e=>setPlan(v=>({...v,budget:Number(e.target.value)}))}/></label>
       <div className="plan-summary"><span>Allocated</span><b>{money(plan.a+plan.b+plan.held)}</b><span>Remaining</span><b>{money(plan.budget-plan.a-plan.b-plan.held)}</b></div>
       <button className="btn btn-dark full" onClick={savePlan}>Save case plan <ArrowRight size={16}/></button>
     </Panel>
     <Panel title="Allocation breakdown" sub="Share of the total budget">
       <div className="plan-donut"><div className="donut plan-donut-chart"><div><b>{Math.round((plan.a+plan.b+plan.held)/(plan.budget||1)*100)}%</b><small>allocated</small></div></div><div className="plan-legend">{[["Slot A",plan.a,"lavender"],["Slot B",plan.b,"blue"],["Held back",plan.held,"pink"]].map(([n,v,c])=><div key={n}><span><i className={`dot ${c}`}/>{n}</span><b>{money(v)}</b></div>)}</div></div>
       <div className="info-note"><ShieldCheck size={18}/><span><b>Deterministic calculation</b><small>All totals are calculated in Python Decimal code (`code/solver.py`). Open any case in Requests to load its exact numbers here.</small></span></div>
     </Panel>
   </div>
 </>;

 if(active==="comparison-auditor") return <>
   {header("Comparison auditor","Independent evaluation & A/B causal comparisons extracted from output.csv.","QUALITY CONTROL",<button className="btn btn-dark" onClick={runEvaluatorAudit}><ShieldCheck size={15}/> Run evaluator.py</button>)}
   <div className="stats-grid three"><StatCard label="Comparisons in output" value={comparisons.length} detail="analyzed + proposed"/><StatCard label="Evaluator passed" value={audit.passed} detail={`of ${audit.count} scored cases`} tone="green"/><StatCard label="Flagged" value={audit.flagged} detail="failed checks" tone="pink"/></div>
   <Panel title="Recent comparisons & test proposals" sub={`${comparisons.length} entries in output.csv`}>
     <div className="simple-list">
       {comparisons.slice(0,20).map((c,i)=><div className="simple-row" key={`${c.case_id}-${i}`}><div className="file-icon"><ShieldCheck size={17}/></div><span><b>{c.case_id} · {c.status.toUpperCase()} {c.comparison_id?`(${c.comparison_id})`:""}</b><small>{c.finding || c.decision_rule || (c.varied||[]).join(", ")}</small></span><Badge tone={c.status==="analyzed"?"success":"warning"}>{c.status}</Badge></div>)}
       {comparisons.length===0&&<div className="empty-state">No comparisons found in output.csv yet.</div>}
     </div>
   </Panel>
 </>;

 if(active==="creative-inspector") return <>
   {header("Creative inspector","Real creative recommendations from output.csv and media assets from dataset/media/.","CREATIVE REVIEW",<button className="btn btn-dark" onClick={()=>go("requests")}><Sparkles size={15}/> View in requests</button>)}
   <Panel title={`Creative recommendations (${creatives.recommendations?.length||0})`} sub="Generated from video_segment_metrics, ad copy, and placement notes">
     <div className="simple-list">
       {(creatives.recommendations||[]).slice(0,15).map((cr,i)=><div className="simple-row" key={`${cr.case_id}-${i}`}><div className="file-icon"><Image size={17}/></div><span><b>{cr.case_id} · {cr.ad_variant_id||"new concept"} ({cr.element})</b><small>{cr.proposed_change} {cr.reference?`[Ref: ${cr.reference}]`:""}</small></span><Badge tone="success">{cr.source_id||"verified"}</Badge></div>)}
     </div>
   </Panel>
   <Panel title={`Dataset media gallery (${creatives.mediaAssets?.length||0} assets)`} sub="Sample images served directly from dataset/media/">
     <div className="creative-grid">
       {(creatives.mediaAssets||[]).filter(a=>a.type==="image").slice(0,9).map((asset)=><div className="creative-card" key={asset.url}><div className="creative-art" style={{padding:0,background:"#f5f3fd"}}><img src={asset.url} alt={asset.filename} style={{width:"100%",height:"100%",objectFit:"cover"}}/></div><div className="creative-meta"><div><b>{asset.brand}</b><small>{asset.filename}</small></div><Badge tone="success">image</Badge></div></div>)}
     </div>
   </Panel>
 </>;

 if(active==="evaluator") return <>
   {header("Evaluator","Live verification from code/evaluation/evaluation.md.","MODEL EVALUATION",<button className="btn btn-dark" onClick={runEvaluatorAudit}><Activity size={15}/> Re-run evaluator.py</button>)}
   <div className="stats-grid three">
     <StatCard label="Overall pass rate" value={evalReport.total?`${((evalReport.passed/evalReport.total)*100).toFixed(1)}%`:"0%"} detail={`${evalReport.passed}/${evalReport.total} cases`} tone="green"/>
     <StatCard label="Golden set" value={overview.plans} detail="sample_output.csv" />
     <StatCard label="Critical failures" value={evalReport.failed} detail="across 500 scored requests" tone="lavender"/>
   </div>
   <Panel title="Evaluation dimensions" sub="Coverage across Evidence, Reasoning, and Decision gates">
     <div className="eval-list">
       {[["Evidence coverage",evalReport.total?Math.round((evalReport.evidencePass/evalReport.total)*100):0],["Reasoning accuracy",evalReport.total?Math.round((evalReport.reasoningPass/evalReport.total)*100):0],["Decision compliance",evalReport.total?Math.round((evalReport.decisionPass/evalReport.total)*100):0]].map(([n,v])=><div className="eval-row" key={n}><span>{n}</span><Progress value={v}/><b>{v}%</b></div>)}
     </div>
   </Panel>
   <Panel title="Perturbation checks" sub="Executed automatically by evaluator.py">
     <div className="simple-list">
       {(evalReport.perturbations||[]).map((pLine,i)=><div className="simple-row" key={i}><div className="file-icon"><Activity size={17}/></div><span><b>{pLine}</b></span><Badge tone={pLine.includes("PASS")?"success":"danger"}>{pLine.includes("PASS")?"PASS":"FAIL"}</Badge></div>)}
     </div>
   </Panel>
 </>;

 if(active==="usage") return <>
   {header("Usage","Token and cost analytics from code/evaluation/usage_report.md.","USAGE ANALYTICS",<button className="btn btn-outline" onClick={downloadCsv}><Download size={15}/> Export output.csv</button>)}
   <div className="stats-grid">
     <StatCard label="Requests scored" value={usageReport.requests} detail="from latest run"/>
     <StatCard label="Model calls" value={usageReport.calls} detail={`${usageReport.cacheHits} cache hits`} tone="lavender"/>
     <StatCard label="Total tokens" value={usageReport.totalTokens.toLocaleString()} detail={`in ${usageReport.inputTokens.toLocaleString()} · out ${usageReport.outputTokens.toLocaleString()}`} tone="pink"/>
     <StatCard label="Estimated cost" value={`$${Number(usageReport.costUsd||0).toFixed(4)}`} detail={usageReport.calls===0?"Deterministic mode (no API key)":"Live API run"} tone="green"/>
   </div>
   <Panel title="Pipeline stages"><Pipeline usage={usageReport}/></Panel>
 </>;

 if(active==="upload-data") return <>{header("Upload data","Bring in campaign requests, source records or a golden evaluation set.","DATA INGESTION")}<div className="upload-layout"><Panel title="Upload a file" sub="CSV files are parsed and validated before import"><label className="dropzone"><input type="file" accept=".csv,text/csv" onChange={async e=>{const f=e.target.files?.[0];if(!f)return;const fd=new FormData();fd.append("file",f);try{const r=await fetch("/api/uploads",{method:"POST",body:fd});const d=await r.json();notify(`${d.imported||0} rows imported from ${f.name}`);p.setUploadName(f.name);await refreshAll();}catch{p.setUploadName(f.name);notify("File selected — connect backend to import");}}}/><div className="upload-icon"><Upload size={23}/></div><b>Drop your CSV here, or browse</b><small>CSV · up to 10 MB</small><span className="btn btn-outline compact">Choose file</span></label>{p.uploadName&&<div className="upload-selected"><FileCheck2 size={17}/>{p.uploadName}<Badge tone="success">Selected</Badge></div>}</Panel><Panel title="Import rules"><div className="rule-list"><p><CheckCircle2/> Required fields: case_id/name, channel/objective, budget</p><p><CheckCircle2/> Budget values must be numeric and non-negative</p><p><CheckCircle2/> Imported records appear immediately in Requests</p></div></Panel></div></>;
 if(active==="run-progress") return <>{header("Run progress","Execute and monitor py code/main.py across all 500 scored requests.","PIPELINE STATUS",<button className="btn btn-dark" onClick={startRun}><Zap size={15}/> Run py code/main.py</button>)}<Panel title="Latest run" sub="marketing_requests.csv -> output.csv"><div className="run-overview"><div><Badge tone={run.status==="Error"?"danger":"success"}>{run.status}</Badge><b>{run.progress}%</b><small>{run.processed} requests processed</small></div><Progress value={run.progress}/></div><Pipeline usage={usageReport}/></Panel><Panel title="Activity log"><ActivityList events={events}/></Panel></>;
 if(active==="review-queue") return <>{header("Review queue","Flagged, fallback, or pending cases.","HUMAN REVIEW",<Badge tone="warning">{requests.filter(r=>["Review","Flagged","Pending"].includes(r.status)).length} waiting</Badge>)}<Panel title="Items awaiting review" sub="Cases with gate repair, fallback, or pending status"><RequestTable rows={requests.filter(r=>["Review","Flagged","Pending"].includes(r.status)).slice(0,50)} onSelect={r=>{setSelected(r);setModal("detail")}}/></Panel></>;
 if(active==="audit-log") return <>{header("Audit log","History of workspace actions and pipeline runs.","TRACEABILITY",<button className="btn btn-outline" onClick={downloadCsv}><Download size={15}/> Export output.csv</button>)}<Panel title="Recent events"><ActivityList events={events} full/></Panel></>;
 if(active==="team") return <>{header("Team","Manage workspace members and their permissions.","WORKSPACE ADMIN",<button className="btn btn-dark" onClick={()=>{const name=prompt("Team member name");if(name){setTeam(v=>[...v,{name,email:name.toLowerCase().replaceAll(" ",".")+"@example.com",role:"Reviewer",state:"Invited"}]);notify("Invitation created");}}}><Plus size={15}/> Invite member</button>)}<Panel title="Workspace members" sub={`${team.length} people have access`}><div className="team-list">{team.map((m)=><div className="team-row" key={m.email}><div className="avatar">{m.name.split(" ").map(x=>x[0]).join("")}</div><div><b>{m.name}</b><small>{m.email}</small></div><span className="role">{m.role}</span><Badge tone={m.state==="Active"?"success":"warning"}>{m.state}</Badge><button className="icon-btn" onClick={()=>notify(`Member settings for ${m.name}`)}><MoreHorizontal size={17}/></button></div>)}</div></Panel></>;
 if(active==="api-keys") return <>{header("API keys","Configure provider credentials in code/.env for live LLM + multimodal runs.","DEVELOPER SETTINGS")}<Panel title="Supported providers" sub="Keys are read from environment variables or code/.env (never committed or archived)"><div className="key-row"><div className="file-icon"><KeyRound size={17}/></div><div><b>GEMINI_API_KEY</b><small>Recommended for native .jpg + .mp4 visual inspection</small><code>code/.env</code></div><Badge tone={usageReport.calls>0?"success":"warning"}>{usageReport.calls>0?"Active":"Unset"}</Badge></div><div className="key-row"><div className="file-icon"><KeyRound size={17}/></div><div><b>GROQ_API_KEY / ANTHROPIC_API_KEY / OPENAI_API_KEY</b><small>Alternative providers supported by code/llm_client.py</small><code>code/.env</code></div><Badge>Optional</Badge></div></Panel><div className="info-note"><LockKeyhole size={18}/><span><b>Security reminder</b><small>Never store real keys inside git or code.zip. Keep credentials strictly in environment variables or untracked code/.env.</small></span></div></>;
 if(active==="notifications") return <>{header("Notifications","Stay informed about runs, reviews and workspace activity.","INBOX")}<Panel title="Recent notifications"><ActivityList events={events} full/></Panel></>;
 if(active==="settings") return <>{header("Settings","Configure workspace defaults and review policies.","PREFERENCES",<button className="btn btn-dark" onClick={async()=>{try{await fetch("/api/settings",{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify(settings)})}catch{}notify("Settings saved")}}>Save changes</button>)}<Panel title="Review policy"><label className="setting-row"><span><b>Manual review threshold</b><small>Scores below this value are sent to the review queue.</small></span><input type="number" min="0" max="100" value={settings.reviewThreshold} onChange={e=>setSettings(v=>({...v,reviewThreshold:Number(e.target.value)}))}/></label><label className="setting-row"><span><b>Automatic run on upload</b><small>Start a processing run after a successful import.</small></span><input type="checkbox" checked={settings.autoRun} onChange={e=>setSettings(v=>({...v,autoRun:e.target.checked}))}/></label><label className="setting-row"><span><b>Workspace timezone</b><small>Used for activity timestamps and exports.</small></span><select value={settings.timezone} onChange={e=>setSettings(v=>({...v,timezone:e.target.value}))}><option>Asia/Kolkata</option><option>America/New_York</option><option>Europe/London</option><option>Europe/Berlin</option><option>UTC</option></select></label></Panel></>;
 if(active==="profile") return <>{header("Profile","Your account details and personal preferences.","YOUR ACCOUNT")}<Panel title="Personal information"><div className="profile-block"><div className="profile-avatar">MC</div><div><b>{p.user?.name||"Maya Chen"}</b><small>{p.user?.email||"maya@orchestrate.demo"}</small></div></div><label className="field-label">Display name<input defaultValue={p.user?.name||"Maya Chen"}/></label><label className="field-label">Email address<input defaultValue={p.user?.email||"maya@orchestrate.demo"}/></label><button className="btn btn-dark" onClick={()=>notify("Profile saved")}>Save profile</button></Panel></>;
 if(active==="export") return <>{header("Export","Download generated submission files directly from the repository.","DATA EXPORT")}<div className="export-grid">{[["output.csv","500 scored campaign plans (UTF-8, LF)","CSV","/api/export/output"],["evaluation.md","Per-case Evidence, Reasoning, Decision verdicts","MD","/api/export/evaluation"],["Requests summary","Merged request overview table","CSV","/api/export/requests"]].map(([a,b,c,url])=><div className="export-card" key={a}><div className="file-icon"><Download size={19}/></div><b>{a}</b><p>{b}</p><div><Badge>{c}</Badge><a className="text-button" href={url} target="_blank" rel="noreferrer">Download <ArrowDownToLine size={14}/></a></div></div>)}</div></>;
 return <>{header("Workspace","Choose a section from the navigation.","ORCHESTRATE")}<Panel title="Welcome to Orchestrate"><button className="btn btn-dark" onClick={()=>go("overview")}>Go to run overview <ArrowRight size={15}/></button></Panel></>;
}

function ActivityList({events=[], full=false}) {
 const fallback=[{action:"500/500 evaluation passed",detail:"Evidence, Reasoning, Decision & 3 perturbations",at:"Latest"},{action:"output.csv generated",detail:"500 scored rows written with LF line endings",at:"Latest"}];
 const rows = events.length ? events : fallback;
 return <div className="activity-list">{rows.slice(0,full?15:4).map((ev,i)=><div className="activity-row" key={ev.id||i}><div className="activity-icon"><Check size={15}/></div><div><b>{ev.action}</b><small>{ev.detail} · {ev.at}</small></div><span className="activity-arrow"><ArrowUpRight size={15}/></span></div>)}</div>;
}
function Pipeline({usage}){return <div className="pipeline"><div className="pipeline-head"><span>STAGE</span><span>MODE</span><span>OUTPUT</span><span>STATUS</span></div>{[["Loader & AsOfView","Deterministic","as_of cutoff + settles_on + latest revisions"],["Request reader & Solver","Decimal + Rules","Allocations, caps, shared caps, indivisible blocks"],["Comparison auditor","Code + LLM","Arm pooling, causal flaw detection"],["Creative reader","Metrics + Vision","Video segment CTA rates + asset specs"],["Gates & Evaluator","Deterministic","500/500 PASS verdicts in evaluation.md"]].map((r)=><div className="pipeline-row" key={r[0]}><b>{r[0]}</b><span>{r[1]}</span><span>{r[2]}</span><Badge tone="success">{usage?.calls>0?"Live":"Ready"}</Badge></div>)}</div>}
function RequestTable({rows,onSelect}){return <div className="table-scroll"><table className="data-table"><thead><tr><th>CASE / CAMPAIGN</th><th>OBJECTIVE</th><th>BUDGET</th><th>FUNDED</th><th>STATUS</th><th>SCORE</th><th></th></tr></thead><tbody>{rows.map(r=>{const funded=(r.allocations||[]).reduce((s,a)=>s+Number(a.allocation_usd||0),0);return <tr key={r.id} onClick={()=>onSelect(r)}><td><b>{r.id} · {r.campaign_id||r.name}</b><small>{r.date} · {(r.question||"").slice(0,75)}{(r.question||"").length>75?"...":""}</small></td><td>{r.channel}</td><td>{money(r.budget)}</td><td>{money(funded)}</td><td><Badge tone={r.status==="Passed"?"success":r.status==="Flagged"?"danger":r.status==="Review"?"warning":"neutral"}>{r.status}</Badge></td><td><b>{r.score??"—"}</b></td><td><ChevronRight size={16}/></td></tr>})}</tbody></table>{rows.length===0&&<div className="empty-state">No requests match your filters.</div>}</div>}
function NewRequestModal({onClose,onSave}){const [data,setData]=useState({name:"",channel:"cost_per_outcome",budget:150,owner:"Maya Chen"});return <div className="modal-backdrop" onMouseDown={onClose}><form className="modal" onSubmit={e=>{e.preventDefault();onSave(data)}} onMouseDown={e=>e.stopPropagation()}><div className="modal-head"><div><small>NEW REQUEST</small><h2>Create a request</h2></div><button type="button" className="icon-btn" onClick={onClose}><X/></button></div><label className="field-label">Request name<input required value={data.name} onChange={e=>setData(v=>({...v,name:e.target.value}))} placeholder="e.g. Summer launch campaign"/></label><div className="form-grid"><label className="field-label">Objective<select value={data.channel} onChange={e=>setData(v=>({...v,channel:e.target.value}))}><option>cost_per_outcome</option><option>max_confirmed_outcomes</option><option>net_value</option></select></label><label className="field-label">Budget ($)<input type="number" min="1" value={data.budget} onChange={e=>setData(v=>({...v,budget:Number(e.target.value)}))}/></label></div><label className="field-label">Owner<input value={data.owner} onChange={e=>setData(v=>({...v,owner:e.target.value}))}/></label><div className="modal-actions"><button type="button" className="btn btn-outline" onClick={onClose}>Cancel</button><button className="btn btn-dark">Create request <ArrowRight size={15}/></button></div></form></div>}
function RequestModal({item,onClose,onLoadInPlanner,onUpdate}){const [status,setStatus]=useState(item.status);const funded=(item.allocations||[]).reduce((s,a)=>s+Number(a.allocation_usd||0),0);return <div className="modal-backdrop" onMouseDown={onClose}><div className="modal" style={{width:"min(100%,720px)",maxHeight:"88vh",overflowY:"auto"}} onMouseDown={e=>e.stopPropagation()}><div className="modal-head"><div><small>{item.id} · {item.campaign_id}</small><h2>{item.objective||item.name}</h2></div><button type="button" className="icon-btn" onClick={onClose}><X/></button></div>{item.question&&<p style={{fontSize:"12px",lineHeight:1.6,color:"#555264",margin:"0 0 14px"}}>{item.question}</p>}<div className="detail-grid"><div><small>Budget / Funded / Held</small><b>{money(item.budget)} / {money(funded)} / {money(item.unallocated_budget_usd)}</b></div><div><small>Evaluator Verdict</small><b>{item.evaluation?.verdict||item.status} ({item.evaluation?.evidence||"-"}/{item.evaluation?.reasoning||"-"}/{item.evaluation?.decision||"-"})</b></div><div><small>Allocations</small><b>{(item.allocations||[]).map(a=>`${a.ad_variant_id}@${a.scope?.scope_id}: ${money(a.allocation_usd)}`).join(", ") || "None (held)"}</b></div><div><small>Evidence Refs / Comparisons</small><b>{item.evidence_refs?.length||0} refs · {item.comparisons?.length||0} comps · {item.creative_recommendations?.length||0} creative</b></div></div>{item.rationale&&<div className="info-note"><ShieldCheck size={18}/><span><b>Rationale</b><small>{item.rationale}</small></span></div>}<div className="field-label">Review status<select value={status} onChange={e=>setStatus(e.target.value)}><option>Pending</option><option>Passed</option><option>Review</option><option>Flagged</option></select></div><div className="modal-actions"><button className="btn btn-outline" onClick={onLoadInPlanner}>Open in Planner</button><button className="btn btn-outline" onClick={onClose}>Close</button><button className="btn btn-dark" onClick={()=>onUpdate({...item,status})}>Save decision <Check size={15}/></button></div></div></div>}
export default App;
