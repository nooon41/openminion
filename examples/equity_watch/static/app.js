/* Local research workspace; all source/model content is escaped before rendering. */
let mode = 'live', symbol = 'NVDA', csrf = '', state, polling = false, eventKey = '', briefDay = '';
const $ = id => document.getElementById(id);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const statuses = {documented:'Documented',corroborated:'Corroborated',issuer_statement:'Company statement',single_source:'One source chain',conflicting:'Conflicting evidence',unverified:'Unverified'};
const stageNames = {collection:'Sources collected',collection_error:'Source unavailable',started:'Investigation started',investigating:'Investigating news',tool:'Tool called',failed:'Investigation failed',investigation_finished:'Investigation finished'};
const dateLabel = value => value ? String(value).slice(0,10) : 'Unknown date';
function sourceButton(id,label){return `<button class="text-button" data-document="${escape(id)}">${escape(label)}</button>`;}
function renderEvents(){
  const filter=$('status-filter').value;
  const key=JSON.stringify([state.events,filter]);if(key===eventKey)return;eventKey=key;
  const events=state.events.filter(e=>filter==='material'?e.chart_eligible===true:filter==='all'||e.claims.some(c=>c.status===filter));
  $('event-list').innerHTML=events.length?events.map(event=>`<article class="event" id="event-${escape(event.id)}"><div class="event-meta"><span class="topic">${escape(event.topic)}</span><span>${escape(dateLabel(event.event_date))}</span><span>Agent analysis</span></div><h3>${escape(event.title)}</h3><p class="summary">${escape(event.summary)}</p><div class="context"><strong>Potential price relevance</strong>${event.price_relevance?`<span class="badge">${escape(event.price_relevance.materiality)} materiality · ${escape(event.price_relevance.novelty)}</span><p>${escape(event.price_relevance.mechanism)}</p><small>${event.chart_eligible?'Qualifies for a chart marker; actual price effects remain unproven.':'Excluded from chart: low or unclear relevance, recap, or insufficient supporting evidence.'}</small>`:'Not assessed under the materiality criteria; excluded from chart.'}</div><div class="context"><strong>How this changes the context</strong>${escape(event.context_change)}</div><div class="horizons"><div><strong>Days — weeks · hypothesis</strong><p>${escape(event.short_term)}</p></div><div><strong>Months — quarters · hypothesis</strong><p>${escape(event.long_term)}</p></div></div><div>${event.claims.map(claim=>`<div class="claim"><div class="claim-head"><p>${escape(claim.text)}</p><span class="badge ${escape(claim.status)}">${escape(statuses[claim.status])}</span></div><small>${escape(claim.explanation)}</small><details><summary>Evidence · ${claim.evidence.length}</summary>${claim.evidence.map(e=>{const doc=state.documents.find(d=>d.id===e.document_id);return `<blockquote>${escape(e.quote)}</blockquote><div class="evidence-meta">${sourceButton(e.document_id,doc?.title||e.document_id)}<span>${escape(e.relation)}</span></div><p class="muted">Origin: ${escape(e.origin)}. ${escape(e.origin_basis)}</p>`;}).join('')}</details></div>`).join('')}</div><div class="watch"><strong>What to check next</strong><ul>${event.watch_next.map(x=>`<li>${escape(x)}</li>`).join('')}</ul><strong>Uncertainties</strong><ul>${event.uncertainties.map(x=>`<li>${escape(x)}</li>`).join('')}</ul></div></article>`).join(''):'<div class="empty">No matching material events yet. Archived sources remain below.<br>Investigate a publication to assess its financial relevance, or choose All researched events to review earlier reports.</div>';
}
function render(){
  $('company').textContent=mode==='demo'?'Aster Compute':state.company;
  $('company-note').textContent=mode==='demo'?'Fictional company · October — December 2026 history':`${symbol} · public news and company disclosures`;
  $('stock').disabled=mode==='demo';
  if(!$('stock').dataset.populated){$('stock').innerHTML=state.stocks.map(stock=>`<option value="${escape(stock.symbol)}">${escape(stock.symbol)} · ${escape(stock.company)}</option>`).join('');$('stock').dataset.populated='true';}
  $('stock').value=symbol;
  $('price-panel').hidden=mode==='demo';
  $('sdk').textContent=state.sdk_version;
  $('backend').textContent=state.backend;
  $('mode-note').textContent=mode==='demo'?'DEMO CORPUS: all documents are fictional. A real model performs the analysis through OpenMinion and our ChatGPT connector.':'LIVE SOURCES: company disclosures and news search. Coverage is partial; source failures appear in the activity log.';
  $('document-count').textContent=state.documents.length;
  $('event-count').textContent=state.daily_briefs.length;
  $('nav-count').textContent=state.events.length;
  const dates=state.documents.map(d=>d.published).filter(Boolean).sort();
  $('coverage').textContent=dates.length?`${dateLabel(dates[0])} — ${dateLabel(dates.at(-1))}`:'Collect sources to get started';
  const last=state.runs[0];
  $('run-state').textContent=state.busy?'Researching…':last?.state==='failed'?'Needs attention':'Ready';
  $('last-run').textContent=last?`Last run: ${dateLabel(last.started)} · ${last.state}`:'No investigations yet';
  $('investigate').disabled=state.busy;
  $('collect').disabled=state.busy;
  $('pulse').classList.toggle('running',state.busy);
  renderDailyBrief();
  const errors=last?.payload.errors||[];
  $('error').hidden=!errors.length;
  $('error').textContent=errors.map(e=>`${e.type}: ${e.message}`).join('\n');
  $('source-list').innerHTML=state.documents.length?state.documents.map(d=>`<div class="source-row"><div class="source-date">${escape(dateLabel(d.published))}</div><div><button data-document="${escape(d.id)}">${escape(d.title)}</button><p>${escape(d.kind)} · ${d.processed?'Researched':'Archived'}${d.error?' · Read error: '+escape(d.error):''}</p></div></div>`).join(''):'<p class="muted">The archive is empty.</p>';
  $('activity-list').innerHTML=state.activity.slice(-10).reverse().map(a=>`<div class="log-row"><time>${escape(a.at.slice(11,19))} UTC</time><b>${escape(stageNames[a.stage]||a.stage)}</b><p>${escape(a.name||a.source||a.title||a.message||a.run_id||'')}${a.arguments?' · '+escape((['submit_analysis','submit_daily_brief'].includes(a.name)?'Typed report submitted':JSON.stringify(a.arguments).slice(0,240))):''}${a.found!==undefined?' · '+a.found+' sources':''}</p></div>`).join('');
  $('run-list').innerHTML=state.runs.slice(0,4).map(r=>{const e=r.payload.results?.[0]?.evidence;return `<details><summary>${escape(r.state)} · ${escape(r.id.slice(0,8))}</summary><p>SDK ${escape(r.payload.sdk_version)}${e?' · '+e.tool_calls.length+' tools · '+e.duration_seconds+' sec.':''}</p><pre>${escape(JSON.stringify(e?{run_id:e.sdk_run_id,session_id:e.session_id,thread_id:e.thread_id,stats:e.stats}:r.payload,null,2))}</pre></details>`;}).join('');
  $('demo-mode').classList.toggle('selected',mode==='demo');
  $('live-mode').classList.toggle('selected',mode==='live');
  renderEvents();
  renderChart();
}
async function refresh(){
  if(polling)return;
  polling=true;
  const requestedMode=mode, requestedSymbol=symbol;
  try{const response=await fetch(`/api/state?mode=${requestedMode}&symbol=${requestedSymbol}`);if(!response.ok)throw new Error('Unable to load workspace state');const nextState=await response.json();if(mode!==requestedMode||symbol!==requestedSymbol)return;state=nextState;csrf=state.csrf;render();}catch(error){$('error').hidden=false;$('error').textContent=error.message;}finally{polling=false;if(mode!==requestedMode||symbol!==requestedSymbol)refresh();}
}
async function run(action){
  $('investigate').disabled=true;$('collect').disabled=true;
  try{const response=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({mode,action,symbol})});const result=await response.json();if(!response.ok)throw new Error(result.error);await refresh();}catch(error){$('error').hidden=false;$('error').textContent=error.message;}
}
$('demo-mode').addEventListener('click',()=>{mode='demo';briefDay='';refresh();});
$('live-mode').addEventListener('click',()=>{mode='live';briefDay='';refresh();loadPrices();});
$('investigate').addEventListener('click',()=>run('investigate'));
$('collect').addEventListener('click',()=>run('collect'));
$('stock').addEventListener('change',()=>{symbol=$('stock').value;eventKey='';briefDay='';$('event-list').textContent='Loading company research…';$('overview-text').textContent='Loading company research…';$('source-list').textContent='Loading sources…';refresh();loadPrices();});
$('brief-day').addEventListener('change',()=>selectBriefDay($('brief-day').value));
$('generate-brief').addEventListener('click',generateDailyBrief);
$('price-period').addEventListener('change',loadPrices);
$('refresh-prices').addEventListener('click',loadPrices);
$('status-filter').addEventListener('change',renderEvents);
$('close-dialog').addEventListener('click',()=>$('document-dialog').close());
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-document]');if(!button)return;
 try{const response=await fetch('/api/document/'+encodeURIComponent(button.dataset.document));if(!response.ok)throw new Error('Document unavailable');const d=await response.json();$('document-title').textContent=d.title;$('document-meta').textContent=`${d.url} · ${dateLabel(d.published)} · ${d.kind}`;$('document-text').textContent=d.text||'The agent has not read the full text yet. Search metadata is not evidence.';$('document-link').hidden=d.mode!=='live'||!d.url.startsWith('https://');$('document-link').href=d.mode==='live'&&d.url.startsWith('https://')?d.url:'#';$('document-dialog').showModal();}catch(error){$('error').hidden=false;$('error').textContent=error.message;}
});
refresh();loadPrices();setInterval(refresh,2500);
