/* Daily prices and dated source/event markers; no causal attribution. */
let priceData, priceLoading = false, priceError = '', priceRequest = 0, selectedDay = '', chartKey = '';
const dayTime = date => Date.parse(date.slice(0,10) + 'T00:00:00Z');
const priceLabel = value => new Intl.NumberFormat('en-US', {maximumFractionDigits:2,minimumFractionDigits:2}).format(value);
async function loadPrices(){
  const request=++priceRequest, requestedSymbol=symbol, period=$('price-period').value;
  priceLoading=true;priceError='';priceData=undefined;selectedDay='';chartKey='';renderChart();
  try{
    const response=await fetch(`/api/prices?symbol=${requestedSymbol}&period=${period}`);
    const result=await response.json();
    if(!response.ok)throw new Error(result.error||'Price history unavailable');
    if(request!==priceRequest)return;
    priceData=result;
  }catch(error){if(request===priceRequest)priceError=error.message;}
  finally{if(request===priceRequest){priceLoading=false;renderChart();}}
}
function markerGroups(){
  const groups=new Map(), points=priceData.points;
  const add=brief=>{
    const time=dayTime(brief.day);
    if(!Number.isFinite(time)||time<dayTime(points[0].date)||time>dayTime(points.at(-1).date))return;
    const point=points.find(point=>dayTime(point.date)>=time);
    const group=groups.get(point.date)||{point,briefs:[]};
    group.briefs.push(brief);groups.set(point.date,group);
  };
  if(state?.symbol===symbol&&state.mode==='live'){
    state.daily_briefs.filter(brief=>brief.chart_eligible).forEach(add);
  }
  return groups;
}
function renderChart(){
  if(mode==='demo')return;
  const key=JSON.stringify([symbol,priceLoading,priceError,priceData?.fetched_at,state?.symbol,state?.daily_briefs]);
  if(key===chartKey)return;chartKey=key;
  $('chart-selection').hidden=true;
  $('price-title').textContent=`${symbol} · daily price history`;
  if(priceLoading||!priceData){
    $('price-chart').textContent=priceError||'Loading daily prices…';
    $('price-quote').textContent='';$('price-source').textContent='';return;
  }
  const points=priceData.points, first=points[0], last=points.at(-1), width=1000, height=290;
  const closes=points.map(p=>p.close), low=Math.min(...closes), high=Math.max(...closes), padding=Math.max((high-low)*.12,low*.005);
  const min=low-padding,max=high+padding;
  const x=date=>58+(dayTime(date)-dayTime(first.date))/(dayTime(last.date)-dayTime(first.date))*920;
  const y=close=>245-(close-min)/(max-min)*220;
  const line=points.map((p,i)=>`${i?'L':'M'}${x(p.date).toFixed(2)},${y(p.close).toFixed(2)}`).join(' ');
  const grid=Array.from({length:5},(_,i)=>{const value=min+(max-min)*i/4,position=y(value);return `<line x1="58" y1="${position}" x2="978" y2="${position}" class="chart-grid"/><text x="48" y="${position+4}" text-anchor="end">${priceLabel(value)}</text>`;}).join('');
  const dates=[first,points[Math.floor(points.length/2)],last].map((point,i)=>`<text x="${x(point.date)}" y="277" text-anchor="${i===0?'start':i===2?'end':'middle'}">${escape(point.date)}</text>`).join('');
  const markers=[...markerGroups().values()].map(group=>`<g class="chart-marker" role="button" tabindex="0" data-chart-day="${escape(group.point.date)}" aria-label="${escape(group.point.date)}: ${group.briefs.length} daily consensus reports"><title>${escape(group.point.date)} · ${group.briefs.length} daily consensus reports</title><line x1="${x(group.point.date)}" y1="${y(group.point.close)}" x2="${x(group.point.date)}" y2="250"/><circle cx="${x(group.point.date)}" cy="${y(group.point.close)}" r="7"/></g>`).join('');
  $('price-chart').innerHTML=`<svg viewBox="0 0 ${width} ${height}" aria-label="${escape(symbol)} daily prices with potential price-relevance markers"><defs><linearGradient id="price-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#5d8c6b" stop-opacity=".2"/><stop offset="1" stop-color="#5d8c6b" stop-opacity="0"/></linearGradient></defs>${grid}<path d="${line} L978,245 L58,245 Z" fill="url(#price-fill)"/><path d="${line}" class="price-line"/>${dates}${points.map(point=>`<circle class="price-point" cx="${x(point.date)}" cy="${y(point.close)}" r="5"><title>${escape(point.date)} · ${priceLabel(point.close)} ${escape(priceData.currency)}</title></circle>`).join('')}${markers}</svg>`;
  const change=(last.close/first.close-1)*100;
  $('price-title').textContent=`${symbol} · daily price history`;
  $('price-quote').innerHTML=`<strong>${priceLabel(last.close)} <small>${escape(priceData.currency)}</small></strong><span class="${change>=0?'positive':'negative'}">${change>=0?'+':''}${change.toFixed(2)}% over selected period</span><small>Latest bar · ${escape(last.date)}</small>`;
  $('price-source').innerHTML=`<a href="${escape(priceData.source_url)}" target="_blank" rel="noopener noreferrer">${escape(priceData.source)}</a> · daily closes · retrieved ${escape(priceData.fetched_at.slice(0,16).replace('T',' '))} UTC · cached for up to 5 minutes · ${escape(priceData.timezone)}`;
  $('chart-note').textContent=state?.daily_briefs.some(brief=>brief.chart_eligible)?'Each marker opens a daily consensus with material developments and source evidence.':'No material daily brief yet. Choose a publication date and generate a daily consensus. Raw headlines and individual reports do not create chart markers.';
  if(selectedDay)selectChartDay(selectedDay);
}
function selectChartDay(day){
  const group=markerGroups().get(day);if(!group)return;
  selectedDay=day;
  $('chart-selection').hidden=false;
  $('chart-selection').innerHTML=`<div class="section-top"><h3>${escape(day)} · ${priceLabel(group.point.close)} ${escape(priceData.currency)}</h3><button class="text-button" id="clear-chart-selection">Clear selection</button></div>${group.briefs.map(brief=>`<div class="marker-item"><span class="badge">${escape(brief.day)} · ${escape(brief.confidence)} confidence</span> <a href="#daily" data-brief-day="${escape(brief.day)}">Open daily consensus ↗</a><p>${escape(brief.summary)}</p><p class="muted">Facts: ${escape(brief.fact_consensus)} · Implications: ${escape(brief.impact_consensus)}</p></div>`).join('')}`;
  $('clear-chart-selection').addEventListener('click',()=>{selectedDay='';$('chart-selection').hidden=true;});
}
document.addEventListener('click',event=>{
  const marker=event.target.closest('[data-chart-day]');
  if(marker)selectChartDay(marker.dataset.chartDay);
});
document.addEventListener('keydown',event=>{
  const marker=event.target.closest('[data-chart-day]');
  if(marker&&(event.key==='Enter'||event.key===' ')){event.preventDefault();selectChartDay(marker.dataset.chartDay);}
});
