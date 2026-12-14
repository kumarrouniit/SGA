'use strict';
const $ = id => document.getElementById(id);
const modules = {technical:'Technical SEO', onpage:'On-page', links:'Internal links', keywords:'Keywords',content:'Advanced content',structured:'Structured data',competitors:'Competitor intelligence',backlinks:'Backlink intelligence',performance:'Performance',research:'Advanced keyword research'};
let selectedRun = null, current = null, offset = 0, poll = null, properties = [], catalog = [];
function node(tag, text, cls) {const el=document.createElement(tag); if(text!==undefined) el.textContent=text; if(cls) el.className=cls; return el;}
function message(text='') {$('message').textContent=text;}
function csrf() {return document.cookie.split('; ').find(x=>x.startsWith('__Host-sga_csrf=')||x.startsWith('sga_csrf_dev='))?.split('=').slice(1).join('=') || '';}
async function api(path, options={}) {
  const res=await fetch('/api/v1'+path, {...options, credentials:'same-origin', cache:'no-store', headers:{'Content-Type':'application/json','X-CSRF-Token':csrf(),...(options.headers||{})}});
  if(!res.ok) {if(res.status===401) signedOut(); let body;try{body=await res.json();}catch{} throw new Error(typeof body?.detail==='string'?body.detail:Array.isArray(body?.detail)?validationMessage(body.detail):`Request failed (${res.status}).`);}
  return res.status===204?null:res.json();
}
function validationMessage(details){
  const specialist=details.filter(x=>x.loc.some(part=>String(part).includes('SpecialistRunRequest')));
  const relevant=catalog.find(x=>x.id===$('audit-type').value)?.input==='evidence'&&specialist.length?specialist:details;
  return relevant.slice(0,4).map(x=>x.loc.filter(part=>!String(part).includes('function-after')).join('.')+': '+x.msg).join(' • ');
}
function signedOut(){clearTimeout(poll); $('workspace').hidden=true; $('login-panel').hidden=false; $('logout').hidden=true; for(const id of ['runs','findings','metrics','limitations','research-results','module-summaries','report-url','run-state','property'])$(id).replaceChildren();$('url').value='';$('evidence').value='';$('specialist-evidence').value='';$('report-panel').hidden=true;properties=[];current=null;selectedRun=null;}
async function loadWorkspace(){
  const session=await api('/auth/session');$('add-website').hidden=!session.account.roles.includes('administrator');
  await loadCatalog();
  properties=await api('/properties'); $('property').replaceChildren();
  for(const p of properties) {const option=node('option',p.display_name);option.value=p.property_id;$('property').append(option);}
  $('run-button').disabled=!properties.length;
  if(!properties.length) message('No active property assignment. Administrators can use Add a website above to enroll a public HTTPS site.');
  propertyChanged(); auditTypeChanged(); $('login-panel').hidden=true;$('workspace').hidden=false;$('logout').hidden=false;
  await history();
  if(selectedRun) await openRun(selectedRun);
}
function propertyChanged(){const p=properties.find(x=>x.property_id===$('property').value);$('url').value=p?.hosts.length?'https://'+p.hosts[0]+'/':'';}
async function history(){
  const runs=await api(`/audit-runs?limit=20&offset=${offset}`); $('runs').replaceChildren();$('empty').hidden=!!runs.length;
  for(const run of runs){
    const tr=node('tr');const site=node('td');site.append(node('strong',run.requested_url),node('p',run.run_kind==='website'?'Full website audit':'Audit'));tr.append(site,node('td',new Date(run.created_at).toLocaleString()));const td=node('td');td.append(node('span',run.status,'status '+run.status));tr.append(td);const action=node('td');const b=node('button','View report →','quiet');b.onclick=()=>openRun(run.run_id).catch(e=>message(e.message));action.append(b);tr.append(action);$('runs').append(tr);
    if(run.child_count){const nested=node('tr');const cell=node('td');cell.colSpan=4;const detail=node('details');detail.append(node('summary',`Keyword research batches (${run.child_count})`));const content=node('div');detail.append(content);let loaded=false;detail.ontoggle=async()=>{if(!detail.open||loaded)return;loaded=true;content.append(node('p','Loading batch reports…'));try{const children=await api('/audit-runs/'+run.run_id+'/children?limit=100');content.replaceChildren(node('p','Supporting keyword research reports. The URL identifies the first page in each batch.'));for(const child of children){const row=node('div',undefined,'finding');const button=node('button','Open batch →','quiet');button.onclick=()=>openRun(child.run_id).catch(e=>message(e.message));row.append(node('strong',`Research batch · ${child.status}`),node('p','First page: '+child.requested_url),button);content.append(row);}}catch(error){loaded=false;content.replaceChildren(node('p',error.message));}};cell.append(detail);nested.append(cell);$('runs').append(nested);}
  }
  $('previous').disabled=offset===0;$('next').disabled=runs.length<20;$('page-label').textContent='Page '+(offset/20+1);
}
async function openRun(id){
  clearTimeout(poll);selectedRun=id;location.hash='run='+id;
  const run=await api('/audit-runs/'+id+'/view');if(id!==selectedRun)return;
  current=run;$('report-panel').hidden=false;$('report-url').textContent=run.requested_url;
  $('run-state').textContent=run.status==='running'?'Audit in progress. You can leave this page; its result will remain in history.':(run.error||'Audit '+run.status+'.');
  const fullSite=!!run.report?.full_site;
  for(const exportId of ['download','download-actions','download-handoff'])$(exportId).hidden=fullSite;
  $('download-markdown').textContent=fullSite?'Download full SEO audit (.md) ↓':'Download Markdown ↓';
  $('download').disabled=!run.report;$('download-actions').disabled=!run.report||!!run.report.handoff_verification;$('download-markdown').disabled=!run.report||!!run.report.handoff_verification;$('download-handoff').disabled=!run.report||!!run.report.handoff_verification;renderReport();
  if(run.status==='running') poll=setTimeout(async()=>{try{await history();await openRun(id);}catch(e){message(e.message);}},2000);
}
function moduleFindings(result,name){
  if(name!=='research'||result?.batches)return result?.findings||[];
  return [...(result?.page_overlap_findings||[]),...(result?.topic_gap_findings||[]),...(result?.recommendations||[])].map(f=>({...f,title:f.title||(f.kind||f.classification||f.finding_id||'Research finding').replaceAll('_',' '),recommendation:f.editorial_or_technical_action||f.rationale,priority:f.priority||'info'}));
}
$('research-report').onclick=async()=>{if(!current?.report?.keywords)return;const source=current.run_id;$('research-report').disabled=true;message();try{const run=await api('/audit-runs/'+source+'/research',{method:'POST'});offset=0;await history();await openRun(run.run_id);}catch(e){message(e.message);renderReport();}};
$('verify-handoff').onclick=async()=>{
  if(!current?.report?.can_verify_handoff)return;
  const source=current.run_id;
  $('verify-handoff').disabled=true;message();
  try{
    const run=await api('/audit-runs/'+source+'/verify-handoff',{method:'POST'});
    offset=0;await history();await openRun(run.run_id);
  }catch(error){message(error.message);}
  finally{$('verify-handoff').disabled=false;}
};
function renderHandoffVerification(report){
  const panel=$('handoff-verification');
  const rows=report?.handoff_verification;
  if(!rows)return;
  panel.append(node('h3','Website fix verification'));
  const baseline=node('button','Open original handoff audit →','quiet');
  baseline.onclick=()=>openRun(report.source_run_id).catch(error=>message(error.message));
  panel.append(baseline);
  const count=state=>rows.filter(row=>row.state===state).length;
  panel.append(node('p',count('verified')+' verified · '+count('pending')+' pending · '+count('unavailable')+' could not be checked'));
  const table=node('table');
  const header=node('tr');
  for(const title of ['Check','URL','Status','Observed evidence'])header.append(node('th',title));
  const head=node('thead');head.append(header);table.append(head);
  const body=node('tbody');
  for(const row of rows){
    const tr=node('tr');
    for(const value of [row.check,row.url,row.state,row.detail])tr.append(node('td',value));
    body.append(tr);
  }
  table.append(body);panel.append(table);
}
function renderAnswerReadiness(readiness){
  if(!readiness)return;
  const card=node('article',undefined,'finding');
  card.append(node('h3','Answer engine readiness'));
  card.append(node('p',`Page evidence available for ${readiness.pages_with_evidence} of ${readiness.successful_pages} successful pages. Paragraphs observed after ${readiness.headings_with_paragraph} of ${readiness.question_headings} question headings.`));
  card.append(node('p',readiness.scope));
  if(readiness.pages.length){
    const details=node('details');
    details.append(node('summary','Show question headings and excerpts'));
    for(const page of readiness.pages){
      details.append(node('h4',page.url));
      const questions=node('ul');
      for(const question of page.questions){
        const item=node('li');
        item.append(node('strong',question.heading),node('p',question.paragraph_excerpt||'No paragraph observed.'));
        questions.append(item);
      }
      details.append(questions);
    }
    card.append(details);
  }
  $('coverage-summary').append(card);
}
function renderSeoDecisions(review){
  if(!review)return;
  const panel=node('section');panel.id='seo-decisions';
  const actions=review.actions||[], mappings=review.alignment||[];
  panel.append(node('h3','Search intent and SEO decisions'),node('p','Decision register · '+mappings.length+' mappings · '+actions.length+' decisions'));
  const totals=new Map();
  for(const m of mappings)totals.set(m.classification,(totals.get(m.classification)||0)+1);
  panel.append(node('p',Array.from(totals,([k,v])=>k+' · '+v).join(' / ')));
  for(const a of actions){
    const card=node('details');card.className='seo-decision';
    card.append(node('summary',[a.priority,a.category,a.issue,a.url].join(' · ')));
    card.append(node('p',a.ref),node('p',JSON.stringify(a.observed)),node('p',a.instructions),node('p',a.verification));
    panel.append(card);
  }
  const mapping=node('details');mapping.append(node('summary','Query and page alignment'));
  for(const m of mappings)mapping.append(node('p',[m.id,m.query,m.url,m.classification,m.diagnostic?.first_gate||m.reason].join(' · ')));
  panel.append(mapping);
  $('coverage-summary').append(panel);
}
function renderReport(){
  for(const id of ['metrics','handoff-verification','coverage-summary','action-plan','limitations','research-results','findings','module-summaries'])$(id).replaceChildren();
  const report=current?.report;$('business-competitors').hidden=!report?.keywords||!!report?.research?.foundation||current.status==='running';$('retry-providers').hidden=!report?.keywords||!!report?.research?.foundation||current.status==='running';$('retry-checks').hidden=!report?.keywords||!!report?.research?.foundation||current.status==='running';$('research-report').hidden=!report?.keywords||!!report?.full_site;$('research-report').disabled=!catalog.find(x=>x.id==='research')?.available;$('verify-handoff').hidden=!report?.can_verify_handoff;renderHandoffVerification(report);if(!report||report.handoff_verification)return;
  if(report.retry_context)$('coverage-summary').append(node('p',(report.retry_context.providers_refreshed?'Updated competitor / backlink checks use the saved crawl from ':'Updated research / performance checks use the saved crawl from ')+report.retry_context.source_audit_created_at+'. The original audit remains in history.'));
  renderSeoDecisions(report.keyword_strategy?.decision_review);
  renderAnswerReadiness(report.answer_readiness);
  const competitorMarkets=report.source_status?.competitors;
  const marketNames={2840:'USA',2356:'India',2784:'UAE',2682:'Saudi Arabia',...competitorMarkets?.market_names};
  if(competitorMarkets?.unsupported_european_markets?.length){
    $('coverage-summary').append(node('p','European markets unavailable from DataForSEO: '+competitorMarkets.unsupported_european_markets.join(', ')+'.'));
  }
  if(report.site_profile){const profile=report.site_profile;const card=node('article',undefined,'finding');card.append(node('h3','Website type: '+profile.website_type.replaceAll('_',' ')),node('p','Confidence: '+profile.confidence+' · Assumed goal: '+profile.assumed_goal));for(const focus of profile.recommended_focus)card.append(node('p',focus));const details=node('details');details.append(node('summary','Why SGA chose this type'));for(const e of profile.evidence)details.append(node('p',e.signal+': '+e.observed+' · '+e.url));for(const limit of profile.limitations)details.append(node('p',limit));card.append(details);$('coverage-summary').append(card);}
  if(report.competitors?.business_markets?.length){
    $('coverage-summary').append(node('h3','Qualified business competitors'));
    for(const market of report.competitors.business_markets){
      for(const business of market.businesses){
        const qualification=market.qualifications.find(q=>q.candidate_id===business.candidate_id);
        const card=node('article',undefined,'finding');
        card.append(node('h3',`${marketNames[market.location_code]||market.location_code} · ${business.name}`),node('p',`${qualification?.classification||'Unqualified'} · confidence: ${qualification?.confidence||'not recorded'}`),node('p','Shared services: '+business.profile.services.join(', ')),node('p','Customer terms: '+business.profile.audiences.join(', ')),node('p','Observed market evidence: '+business.profile.markets.join(', ')));
        for(const page of business.service_pages){const link=node('a',page.url);link.href=page.url;card.append(link,node('p','Service evidence observed: '+page.observed_at));}
        card.append(node('p','Qualification is based on cited website claims. It is not independent verification of sales activity or market share.'));
        $('coverage-summary').append(card);
      }
    }
  }
  for(const failed of competitorMarkets?.failed_markets||[]){
    const button=node('button',`Find more ${marketNames[failed.location_code]||failed.location_code} competitors ↻`,'quiet');
    button.onclick=async()=>{button.disabled=true;message();try{const run=await api('/audit-runs/'+current.run_id+'/retry-checks?providers=true&failed_only=true&expand_market='+failed.location_code,{method:'POST'});offset=0;await history();await openRun(run.run_id);}catch(error){message(error.message);}finally{button.disabled=false;}};
    $('coverage-summary').append(button);
  }
  const all=Object.entries(modules).flatMap(([name])=>moduleFindings(report[name],name).map(f=>({...f,priority:f.priority||f.severity,module:name})));
  for(const [label,value] of [['Pages analyzed',report.pages_collected],[report.action_plan?'Grouped actions':'Findings to review',all.length],['Crawl failures',report.crawl_failures]]){const card=node('div',undefined,'metric');card.append(node('span',label),node('strong',String(value)));$('metrics').append(card);}
  if(report.action_plan){const digest=report.action_plan;
    const table=node('table');const head=node('tr');for(const title of ['Specialist','Execution','Page responses checked','Successful / failed batches'])head.append(node('th',title));table.append(head);
    for(const row of digest.coverage){const tr=node('tr');for(const value of [row.name,row.status,row.page_responses_checked??(row.module==='competitors'&&report.source_status?.competitors?.requested_markets?`Not page based · ${report.source_status.competitors.completed_markets?.length||0}/${report.source_status.competitors.requested_markets.length} markets`:row.module==='backlinks'&&report.source_status?.backlinks?.accepted_records!=null?`Not page based · ${report.source_status.backlinks.accepted_records} backlink observations`:'Not recorded'),`${row.successful_batches} / ${row.failed_batches}`])tr.append(node('td',String(value)));table.append(tr);}
    $('coverage-summary').append(node('h3','Coverage by specialist'),node('p',`${digest.raw_finding_count} original observations grouped into ${digest.grouped_action_count} actions. Cross-page scope: ${digest.global_comparison_scope}.`),table);
    $('action-plan').append(node('h3','Prioritized action plan'));
    for(const [index,action] of digest.actions.slice(0,10).entries()){const card=node('article',undefined,'finding');card.append(node('h3',`${index+1}. ${action.title}`),node('p',`${action.priority} · ${action.evidence_label} · ${action.affected_url_count} URLs · Owner: ${action.owner}`),node('p',action.priority_reason||'Review order follows severity and evidence coverage.'),node('p',action.business_consequence),node('p','Fix / review: '+action.recommendation),node('p','Acceptance check: '+action.acceptance_check),node('p',action.affected_urls.slice(0,3).join(' · ')));$('action-plan').append(card);}
  }
  if(report.research?.foundation){const foundation=report.research.foundation;const card=node('div',undefined,'finding');card.append(node('h3','Keyword research coverage'),node('p',`${foundation.source_response.candidate_count??foundation.source_response.keyword_topic_candidates.length} candidates · ${foundation.keyword_cluster_count??foundation.keyword_clusters.length} clusters · ${foundation.page_mapping_count??foundation.page_mappings.length} page mappings`));$('limitations').append(card);for(const limit of report.research.limitations||[])$('limitations').append(node('p',limit));if(report.source_run_id){const link=node('button','Open source audit','quiet');link.onclick=()=>openRun(report.source_run_id).catch(e=>message(e.message));$('limitations').append(link);}}
  if(report.research?.foundation){
    const foundation=report.research.foundation;
    const sections=[['Keyword candidates', ['Keyword','Intent','Observed pages'],foundation.source_response.keyword_topic_candidates.map(item=>[item.term,item.source_intent.normalized_label,item.associated_page_urls.join(' · ')])],['Page mapping recommendations',['Keyword','Target page','Role / recommendation'],foundation.page_mappings.map(item=>[item.term,item.canonical_target_page,item.role+' / '+item.recommendation])]];
    for(const [title,headings,rows] of sections){const totalRows=title==='Keyword candidates'?(foundation.source_response.candidate_count??rows.length):(foundation.page_mapping_count??rows.length);const detail=node('details');detail.append(node('summary',`${title} (${totalRows})`));const wrap=node('div',undefined,'table-wrap');const table=node('table');const head=node('thead');const tr=node('tr');for(const title of headings)tr.append(node('th',title));head.append(tr);table.append(head);const body=node('tbody');for(const values of rows.slice(0,100)){const row=node('tr');for(const value of values)row.append(node('td',value));body.append(row);}table.append(body);wrap.append(table);detail.append(wrap);if(totalRows>100)detail.append(node('p',`Showing the first 100 of ${totalRows} rows. Download JSON for the complete report.`));$('research-results').append(detail);}
    const diagnostics=node('details');diagnostics.append(node('summary','Research warnings and abstentions'),node('pre',JSON.stringify({warnings:foundation.source_response.warnings,abstentions:foundation.source_response.abstentions,resource_assessment:report.research.resource_assessment},null,2)));$('research-results').append(diagnostics);
  }
  if(report.site_comparisons)$('limitations').append(node('p',`Website-wide comparisons: ${report.site_comparisons.pages_compared} pages · ${report.site_comparisons.internal_links_examined} internal links examined · ${report.site_comparisons.finding_count??report.site_comparisons.findings?.length??0} findings across the full crawl.`));
  if(report.coverage)$('limitations').append(node('p',`Website coverage: ${report.coverage.discovered_urls} URLs discovered · ${report.coverage.attempted_urls} attempted · stopped: ${report.coverage.stop_reason}`));
  const completed=Object.keys(modules).filter(name=>report[name]);$('limitations').append(node('p',`${completed.length} specialists with results: ${completed.map(name=>modules[name]).join(' · ')}`));
  if(report.research?.batches){
    $('limitations').append(node('p',`Automatic research completed ${report.research.batches.length} batches from the collected keyword/content evidence.`));
    for(const batch of report.research.batches){
      const number=batch.batch_index==null?'':' '+batch.batch_index;
      const link=node('button',`Open research batch${number} · ${batch.candidate_observations} candidate observations`,'quiet');
      link.onclick=()=>openRun(batch.run_id).catch(e=>message(e.message));
      $('research-results').append(link);
    }
  }
  for(const [module,source] of Object.entries(report.source_status||{}))$('limitations').append(node('p',`${modules[module]} source: ${source.status}${source.reason?' · '+source.reason:''}`));
  for(const limitation of report.limitations||[])$('limitations').append(node('p',limitation));
  for(const failure of report.failures||[])$('limitations').append(node('p',`${failure.module}: ${failure.reason}`));
  for(const failure of report.source_status?.research?.failed_batch_details||[]){
    $('limitations').append(node('p',`Research batch ${failure.batch_index} · ${failure.reason}`));
  }
  const filtered=all.filter(f=>($('module').value==='all'||f.module===$('module').value)&&($('priority').value==='all'||f.priority===$('priority').value));
  const rank={critical:0,high:1,medium:2,low:3,info:4};filtered.sort((a,b)=>(rank[a.priority]??5)-(rank[b.priority]??5));
  for(const f of filtered.slice(0,250)){
    const card=node('article',undefined,'finding');card.append(node('div',`${modules[f.module]} / ${f.priority||'review'} / ${f.status||'evidence-based finding'}`,'meta'),node('h3',f.title||f.rule_id||'Finding'));
    if(f.affected_url)card.append(node('p',f.affected_url));
    const action=f.recommendation||f.description||f.explanation;if(action)card.append(node('p',typeof action==='string'?action:JSON.stringify(action)));
    const detail=node('details');detail.append(node('summary','Evidence, confidence & limitations'),node('pre',JSON.stringify(f,null,2)));card.append(detail);$('findings').append(card);
  }
  if(!filtered.length)$('findings').append(node('p','No findings match these filters. Review module summaries for unavailable checks and evidence limits.'));
  if(filtered.length>250){
    const exportName=report.full_site?'full SEO audit Markdown':'full JSON report';
    $('findings').append(node('p',`Showing 250 of ${filtered.length} findings. Download the ${exportName} for the full list.`));
  }
  for(const [name,label] of Object.entries(modules)){const result=report[name];if(!result)continue;const detail=node('details');detail.append(node('summary',label),node('p',typeof result.summary==='string'?result.summary:'Detailed specialist results'),node('pre',JSON.stringify(result,null,2)));$('module-summaries').append(detail);}
}
async function loadCatalog(){
  catalog=await api('/modules');
  const sources=await api('/data-sources');$('source-connections').replaceChildren();
  for(const [key,source] of Object.entries(sources)){const card=node('div',undefined,'finding');card.append(node('h3',modules[key]+' · '+source.status),node('p',source.source),node('p',source.requirement));$('source-connections').append(card);}
  $('module-catalog').replaceChildren();$('audit-type').replaceChildren();$('module').replaceChildren();
  const automatic=node('option','Automatic audit · all 10 specialists');automatic.value='automatic';$('audit-type').append(automatic);
  const all=node('option','Shared crawl · all six specialists');all.value='crawl';$('audit-type').append(all);
  const filter=node('option','All modules');filter.value='all';$('module').append(filter);
  for(const item of catalog){
    const option=node('option',item.label+(item.available?'':' · worker unavailable'));option.value=item.id;$('audit-type').append(option);
    const view=node('option',item.label);view.value=item.id;$('module').append(view);
    const card=node('article',undefined,'finding');card.append(node('h3',item.label),node('p',item.input==='crawl'?'Shared crawl evidence':item.available?'Supplied evidence required':'Worker unavailable'),node('p',item.requirement));$('module-catalog').append(card);
  }
}
function auditTypeChanged(){
  const item=catalog.find(x=>x.id===$('audit-type').value);
  const supplied=item?.input==='evidence';
  $('specialist-upload').hidden=!supplied;$('specialist-evidence').required=!!supplied&&item.available;
  $('evidence').disabled=!!supplied;$('pages').disabled=!!supplied;
  $('module-requirement').textContent=$('audit-type').value==='automatic'?'Collect evidence automatically. Research reuses the crawl; other specialists run when their data sources are connected. Source failures are shown in the report.':item?.requirement||'Collect once and run all six crawl-based specialists. No paid AI calls.';
  $('run-button').disabled=!properties.length||(item&&!item.available);
}
$('audit-type').onchange=auditTypeChanged;
$('schema-download').onclick=async()=>{try{const kind=$('audit-type').value;const schema=await api('/modules/'+kind+'/schema');const url=URL.createObjectURL(new Blob([JSON.stringify(schema,null,2)],{type:'application/json'}));const a=node('a');a.href=url;a.download=kind+'-input-schema.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){message(e.message);}};
$('login-form').onsubmit=async e=>{e.preventDefault();message();$('login-button').disabled=true;try{await api('/auth/login',{method:'POST',body:JSON.stringify({login_name:$('login-name').value,password:$('password').value})});$('password').value='';await loadWorkspace();}catch(e){message(e.message);}finally{$('login-button').disabled=false;}};
$('logout').onclick=async()=>{try{await api('/auth/logout',{method:'POST'});signedOut();message();}catch(e){message(e.message);}};
$('audit-form').onsubmit=async e=>{e.preventDefault();message();$('run-button').disabled=true;try{let payload;const kind=$('audit-type').value;const specialist=catalog.find(m=>m.id===kind&&m.input==='evidence');const file=$('evidence').files[0];if(specialist){if(!specialist.available)throw new Error(specialist.requirement);const input=$('specialist-evidence').files[0];if(!input)throw new Error('Upload the selected specialist request JSON first.');if(input.size>9000000)throw new Error('Specialist evidence must be under 9 MB.');payload={module:kind,requested_url:$('url').value,evidence:JSON.parse(await input.text())};}else if(file){if(file.size>10000000)throw new Error('Saved crawl evidence must be under 10 MB.');payload={crawl_evidence:JSON.parse(await file.text())};}else{const p=properties.find(p=>p.property_id===$('property').value);const url=new URL($('url').value);if(url.protocol!=='https:'||!p?.hosts.includes(url.hostname))throw new Error('Choose an HTTPS URL belonging to the selected property.');payload={crawl_request:{url:url.href,max_pages:$('pages').value==='full'?500:Number($('pages').value),max_depth:$('pages').value==='full'?50:1,full_site:$('pages').value==='full'}};}if(kind==='automatic')payload.automatic_specialists=true;else if(!specialist&&kind!=='crawl')payload.modules=[kind];const run=await api('/audit-runs',{method:'POST',body:JSON.stringify(payload)});offset=0;await history();await openRun(run.run_id);$('report-panel').scrollIntoView({behavior:'smooth'});}catch(e){message(e.message);}finally{auditTypeChanged();}};
$('property').onchange=propertyChanged;$('module').onchange=renderReport;$('priority').onchange=renderReport;
$('refresh').onclick=()=>history().catch(e=>message(e.message));
$('previous').onclick=()=>{offset=Math.max(0,offset-20);history().catch(e=>message(e.message));};
$('next').onclick=()=>{offset+=20;history().catch(e=>message(e.message));};
async function downloadAuditFile(path,filename){try{const res=await fetch(path,{credentials:'same-origin',cache:'no-store'});if(!res.ok)throw new Error(`Download failed (${res.status})`);const url=URL.createObjectURL(await res.blob());const a=node('a');a.href=url;a.download=filename;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){message(e.message);}}
$('download').onclick=()=>{if(current?.report)downloadAuditFile('/api/v1/audit-runs/'+current.run_id,'sga-audit-'+current.run_id+'.json');};
$('download-actions').onclick=()=>{if(current?.report)downloadAuditFile('/api/v1/audit-runs/'+current.run_id+'/actions.csv','sga-actions-'+current.run_id+'.csv');};
$('download-handoff').onclick=()=>{if(current?.report)downloadAuditFile('/api/v1/audit-runs/'+current.run_id+'/handoff.md','sga-website-handoff-'+current.run_id+'.md');};
async function init(){const match=location.hash.match(/^#run=([a-f0-9-]{36})$/);if(match)selectedRun=match[1];try{await api('/auth/session');await loadWorkspace();}catch(e){if($('workspace').hidden)return;message(e.message);}}
init();

$('download-markdown').onclick=async()=>{
  if(!current?.report)return;
  const id=current.run_id;
  $('download-markdown').disabled=true;
  try{
    const res=await fetch('/api/v1/audit-runs/'+id+'/markdown',{credentials:'same-origin',cache:'no-store'});
    if(!res.ok)throw new Error('Markdown export failed ('+res.status+'). Refresh and try again.');
    const url=URL.createObjectURL(await res.blob());
    const a=node('a');a.href=url;a.download='sga-audit-'+id+'.md';document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    message('Markdown report prepared. Check your browser downloads.');
  }catch(e){message(e.message);}finally{$('download-markdown').disabled=!current?.report;}
};

$('website-form').onsubmit=async e=>{e.preventDefault();$('add-website-button').disabled=true;message();try{const target=$('new-website-url').value;const created=await api('/properties',{method:'POST',body:JSON.stringify({url:target,display_name:$('new-website-name').value})});await loadWorkspace();$('property').value=created.property_id;propertyChanged();$('url').value=target;$('new-website-url').value='';$('new-website-name').value='';$('add-website').open=false;message('Website added. Run an audit to detect its type and priorities.');}catch(error){message(error.message);}finally{$('add-website-button').disabled=false;}};

$('retry-checks').onclick=async()=>{if(!current?.report)return;$('retry-checks').disabled=true;message();try{const run=await api('/audit-runs/'+current.run_id+'/retry-checks',{method:'POST'});offset=0;await history();await openRun(run.run_id);}catch(error){message(error.message);}finally{$('retry-checks').disabled=false;}};

$('retry-providers').onclick=async()=>{if(!current?.report)return;$('retry-providers').disabled=true;message();try{const run=await api('/audit-runs/'+current.run_id+'/retry-checks?providers=true&failed_only=true',{method:'POST'});offset=0;await history();await openRun(run.run_id);}catch(error){message(error.message);}finally{$('retry-providers').disabled=false;}};

$('business-competitors').onclick=async()=>{if(!current?.report)return;$('business-competitors').disabled=true;message();try{const run=await api('/audit-runs/'+current.run_id+'/retry-checks?business=true',{method:'POST'});offset=0;await history();await openRun(run.run_id);}catch(error){message(error.message);}finally{$('business-competitors').disabled=false;}};
