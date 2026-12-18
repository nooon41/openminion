/* Daily consensus views link every factual point to validated source quotations. */
let dailyKey = '';
function consensusEvidence(brief, reference){
  const event=brief.developments[reference.event_index], claim=event.claims[reference.claim_index];
  return `<div class="claim"><p>${escape(claim.text)} <span class="badge ${escape(claim.status)}">${escape(statuses[claim.status])}</span></p>${claim.evidence.map(e=>`<blockquote>${escape(e.quote)}</blockquote><div class="evidence-meta">${sourceButton(e.document_id,state.documents.find(d=>d.id===e.document_id)?.title||e.document_id)}<span>${escape(e.relation)}</span></div><p class="muted">${escape(e.origin)} · ${escape(e.origin_basis)}</p>`).join('')}</div>`;
}
function consensusSection(title,points,brief,empty){
  return `<section class="consensus-section"><h3>${title}</h3>${points.length?points.map(point=>`<div class="consensus-point"><p>${escape(point.text)}</p><details><summary>Evidence · ${point.references.length} referenced claims</summary>${point.references.map(reference=>consensusEvidence(brief,reference)).join('')}</details></div>`).join(''):`<p class="muted">${empty}</p>`}</section>`;
}
function selectBriefDay(day){
  briefDay=day;$('brief-day').value=day;renderDailyBrief();
}
function renderDailyBrief(){
  if(!briefDay){briefDay=state.documents.find(doc=>doc.published)?.published.slice(0,10)||new Date().toLocaleDateString('en-CA');$('brief-day').value=briefDay;}
  $('generate-brief').disabled=state.busy;
  $('daily-history').innerHTML=state.daily_briefs.length?'Saved briefs: '+state.daily_briefs.slice(0,14).map(item=>`<a href="#daily" data-brief-day="${escape(item.day)}">${escape(item.day)}</a>`).join(' · '):'Publication dates use the archive’s date (UTC when a publication time is supplied).';
  const brief=state.daily_briefs.find(item=>item.day===briefDay);
  const documents=state.documents.filter(doc=>doc.published?.slice(0,10)===briefDay);
  $('brief-badge').textContent=brief?`${brief.day} · ${brief.confidence} confidence`:'Not generated for this date';
  $('overview-text').textContent=brief?.summary||`No daily consensus saved for ${briefDay}. ${documents.length} publications are archived for this date. Collect sources, then generate a brief; historical coverage is partial.`;
  $('limitations').textContent=brief?brief.limitations.join(' · '):'One model reads the available publications, checks alternative origins and combines the evidence. Lack of agreement is reported explicitly.';
  const run=brief?state.runs.find(item=>item.id===brief.run_id):undefined;
  const sdkReply=run?.payload.results?.[0]?.evidence?.sdk_final_reply;
  $('sdk-reply-box').hidden=!sdkReply;$('sdk-reply').textContent=sdkReply||'';
  const key=JSON.stringify([mode,symbol,briefDay,brief]);
  if(key===dailyKey)return;dailyKey=key;
  if(!brief){$('daily-body').innerHTML='';return;}
  const coverage=brief.coverage;
  $('daily-body').innerHTML=`<div class="consensus-status"><span>Facts <b class="badge">${escape(brief.fact_consensus)}</b></span><span>Implications <b class="badge">${escape(brief.impact_consensus)}</b></span><span>Confidence <b class="badge">${escape(brief.confidence)}</b></span></div><p class="muted">Read ${coverage.read_for_day} of ${coverage.discovered_for_day} archived publications for this date, plus ${coverage.read_total-coverage.read_for_day} other documents · ${coverage.searches} searches. Coverage is partial; copies are not independent votes.</p>${consensusSection('Where the evidence agrees',brief.agreements,brief,'No independently supported common conclusion was established.')}${consensusSection('Disagreements and unresolved claims',brief.disagreements,brief,'No evidenced contradiction was recorded; this does not prove that sources agree.')}${consensusSection('Context from previous weeks and months',brief.historical_context,brief,'No historical claim with a source reference was established.')}<div class="horizons"><div><strong>Days — weeks · hypothesis</strong><p>${escape(brief.short_term)}</p></div><div><strong>Months — quarters · hypothesis</strong><p>${escape(brief.long_term)}</p></div></div><h3>Developments reviewed</h3>${brief.developments.length?brief.developments.map((event,index)=>`<details class="daily-development"><summary>${escape(event.title)} · ${escape(event.price_relevance.materiality)} materiality</summary><p>${escape(event.summary)}</p><div class="context"><strong>Potential price relevance · ${escape(event.price_relevance.novelty)}</strong>${escape(event.price_relevance.mechanism)}<p class="muted">${event.chart_eligible?'Qualifies as potentially material; actual price effects remain unproven.':'Does not qualify for a material chart marker.'}</p></div><p>${escape(event.context_change)}</p>${event.claims.map((_,claimIndex)=>consensusEvidence(brief,{event_index:index,claim_index:claimIndex})).join('')}<p class="muted">${event.uncertainties.map(escape).join(' · ')}</p></details>`).join(''):'<p class="muted">No material new development was established from the publications read.</p>'}`;
}
async function generateDailyBrief(){
  if(!$('brief-day').value)return;
  briefDay=$('brief-day').value;
  $('generate-brief').disabled=true;
  try{
    const response=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({mode,symbol,day:briefDay,action:'daily'})});
    const result=await response.json();if(!response.ok)throw new Error(result.error);await refresh();
  }catch(error){$('error').hidden=false;$('error').textContent=error.message;$('generate-brief').disabled=state.busy;}
}
document.addEventListener('click',event=>{
  const link=event.target.closest('[data-brief-day]');
  if(link)selectBriefDay(link.dataset.briefDay);
});
