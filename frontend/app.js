const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)]
const names=JSON.parse(document.body.dataset.names)
const zh=k=>names[k]??k
function terms(){
 const box=$('#definitions')
 if(!box)return
 const topics={finance:'TTM EPS FCF ROIC NOPAT ROE ROA NIM NPL CET1 CAR LCR NSFR',quality:'ROIC ROE FCF CAGR',dividend:'DPS DDM',analysis:'CAGR TTM NOPAT WACC Ke Kd',multiples:'PE-TTM PB PS PCF',screen:'ROIC FCF ROE',industries:'ROIC CAGR',health:'TTM FCF EPS'}
 const methods={forward_pe:'Forward_PE EPS PE',normalized_pe:'PE EPS',historical_pe:'PE-TTM PE EPS',pe_ttm:'PE-TTM EPS',pb_roe:'PB ROE Ke g',ddm:'DDM DPS Ke TV',dividend_reference:'DPS DDM',fcff:'FCFF FCF DCF WACC Kd TV g',fcfe:'FCFE DCF Ke TV g',rim:'RIM CET1 RWA Ke TV',sotp:'SOTP'}
 const focus=(topics[location.hash.slice(1)]||methods[$('#model')?.value]||'PE PE-TTM PB Forward_PE')+' MOS'
 const order=focus.split(' ').map(k=>k.replace('_',' '))
 const entries=all('[data-term]')
 entries.forEach(e=>{e.open=e.dataset.term===order[0]})
 box.append(...entries.sort((a,b)=>(order.indexOf(a.dataset.term)+1||100)-(order.indexOf(b.dataset.term)+1||100)))
}
if(matchMedia('(max-width: 1120px)').matches)$('#terms').open=false
function theme(light){document.body.classList.toggle('light',light)}
theme(localStorage.theme==='light')
$('#theme').onclick=()=>{theme(!document.body.classList.contains('light'));localStorage.theme=document.body.className}
function filter(){
 for(const box of all('.listed')){
  const key=$('#sort').value
  const rank=a=>key&&Number.isFinite(parseFloat(a.dataset[key]))?Number(a.dataset[key]):-Infinity
  const items=[...box.children]
  items.forEach((a,i)=>{a.dataset.order??=i;let d=a.dataset
   a.hidden=($('#strict').checked&&d.rank!=='1')||($('#scope').value==='watch'&&d.watch!=='1')||!(d.symbol+d.name).toLowerCase().includes($('#search').value.trim().toLowerCase())||!d.symbol.startsWith($('#market').value)||!!$('#industry').value&&$('#industry').value!==d.industry})
  if(box.tagName!=='TBODY')box.append(...items.sort((a,b)=>rank(b)-rank(a)||a.dataset.order-b.dataset.order))
 }
 const count=all('.stock:not([hidden])').length+' 家'
 $('#stock-count').textContent=count
 if($('#stock-hits'))$('#stock-hits').textContent=count
 charts()
}
all('aside select').forEach(s=>{const seen=new Set();[...s.options].forEach(o=>seen.has(o.value)?o.remove():seen.add(o.value))})
all('aside input,aside select').forEach(e=>e.oninput=filter)
function plot(el,rows,keys){
 const vals=rows.flatMap(r=>keys.map(k=>r[k])).filter(Number.isFinite)
 if(!vals.length){el.textContent='缺少可绘制的数据，请查看数据健康。';return}
 const w=el.clientWidth||600,h=205,lo=Math.min(0,...vals),hi=Math.max(...vals,1)
 const x=i=>44+(w-64)*(i+.5)/rows.length,y=v=>h-24-(h-42)*(v-lo)/(hi-lo)
 let svg='<svg role="img" viewBox="0 0 '+w+' '+h+'">'
 for(let i=0;i<=4;i++){
  const v=lo+(hi-lo)*i/4
  svg+='<path stroke="var(--edge)" d="M42 '+y(v)+' H'+w+'"/><text x="0" y="'+(y(v)+4)+'" fill="var(--muted)" font-size="10">'+v.toFixed(1)+'</text>'
 }
 keys.forEach((k,n)=>{
  let prev=null
  rows.forEach((r,i)=>{
   const v=r[k],a=x(i),b=y(v),width=(w-64)/rows.length*.57,c=['var(--a)','var(--gold)','#8a98ff','#8a98ff'][n]
   if(!n&&i%Math.ceil(rows.length*(r.label?75:44)/w)===0)svg+='<text x="'+a+'" y="200" text-anchor="middle" fill="var(--muted)" font-size="10">'+(r.label||(r.period||r.date).slice(0,r.period?4:10))+'</text>'
   if(!Number.isFinite(v)){prev=null;return}
   const title='<title>'+(r.period||r.date)+' '+(k==='v'?'亿元':k)+' '+v.toFixed(2)+'</title>'
   if(keys.length===1)svg+='<rect rx="3" opacity=".82" x="'+(a-width/2)+'" y="'+Math.min(b,y(0))+'" width="'+width+'" height="'+Math.abs(b-y(0))+'" fill="'+c+'">'+title+'</rect>'
   else{
    if(prev)svg+='<path stroke="'+c+'" stroke-width="2" d="M'+prev+' L'+a+' '+b+'"/>'
    svg+='<circle fill="'+c+'" cx="'+a+'" cy="'+b+'" r="3">'+title+'</circle>';prev=a+' '+b
   }
  })
 })
 el.innerHTML=svg+'</svg>'
}
function charts(){
 if($('#analysis')?.offsetWidth){
  const rows=JSON.parse($('#value [data-series]').dataset.series).slice(0,16).reverse()
  for(const [id,keys,scale] of [
    ['earnings',['reported_earnings_ttm','statutory_adjusted_earnings_ttm','normalized_operating_earnings_ttm'],1e-8],
    ['sales',['TOTALOPERATEREVE_quarter'],1e-8],
    ['rates',['SALE_EXPENSE_rate','MANAGE_EXPENSE_rate','RESEARCH_EXPENSE_rate'],100]]){
   plot($('[data-analysis="'+id+'"]'),rows.map(r=>{
    const v={period:r.period,label:r.period.slice(0,7)}
    for(const k of keys)if(r[k]!=null)v[k]=r[k]*scale
    return v
   }),keys)
  }
 }
 for(const el of all('[data-monthly]'))if(el.clientWidth)plot(el,JSON.parse(el.dataset.monthly),['value','gap'])
 for(const el of all('.chart')){
  if(!el.clientWidth)continue
  const finance=el.closest('#finance'),freq=finance?$('#frequency').value:'year'
  const k=finance?$('#series').value+(freq==='year'?'':'_'+freq):'PARENTNETPROFIT'
  const rows=JSON.parse(finance?$("#value [data-series]").dataset.series:el.dataset.series).filter(r=>freq!=='year'||r.period.endsWith('12-31')).reverse()
  plot(el,rows.map(r=>({period:r.period,label:freq==='year'?null:r.period.slice(0,7),v:r[k]==null?null:r[k]/1e8})),['v'])
 }
 const bank=$('#bank-trend')
 if(bank?.clientWidth){
  const key=$('#bank-series').value
  const rows=JSON.parse($('#value [data-series]').dataset.series).reverse()
  plot(bank,rows.map(r=>({period:r.period,label:r.period.slice(0,7),'%':r.bank?.[key]})),['%'])
 }
 const t=$('#trend')
 if(t&&t.clientWidth){
  const model=$('#history-model').value, range=$('#range').value
  const rows=JSON.parse(t.dataset.history).map(r=>({date:r.date,market_price:r.market_price,...r.models?.[model]}))
  const end=Date.parse(rows.at(-1).date)
  const table=document.createElement('table')
  const head=table.createTHead().insertRow()
  for(const label of ['日期','模型','状态','收盘','悲观','基准','乐观']){
    const th=document.createElement('th');th.textContent=label;head.append(th)
  }
  const body=table.createTBody()
  for(const r of rows.slice().reverse()){
    const row=body.insertRow()
    for(const v of [r.date.slice(0,19),zh(model),zh(r.model_status||'无记录'),r.market_price,r.bear_value,r.base_value,r.bull_value]){
      const cell=row.insertCell()
      cell.dataset.raw=v??''
      cell.textContent=typeof v==='number'?v.toFixed(2):v??'当期未算出'
    }
  }
  $('#model-records').replaceChildren(table)
  plot(t,rows.filter(r=>range==='ALL'||end-Date.parse(r.date)<=parseInt(range)*(range.endsWith('M')?31:365)*86400000),['market_price','base_value','bear_value','bull_value'])
 }
}
function tab(){
 terms()
 const hash=location.hash||'#value'
 all('article').forEach(a=>a.hidden='#'+a.id!==hash)
 all('nav a').forEach(a=>a.classList.toggle('on',a.hash===hash))
 charts()
}
window.onhashchange=tab;window.onresize=charts
if($('#model')){
 function pick(event){
  const key=event?.target.value??$('#model').value
  $('#model').value=$('#history-model').value=key
  all('.model').forEach(d=>{
   d.hidden=d.dataset.id!==key
   if(!d.hidden)all('#selected-values strong').forEach((e,i)=>e.textContent=JSON.parse(d.dataset.kpi)[i])
  })
  terms()
  if(event)charts()
 }
 $('#model').oninput=$('#history-model').oninput=pick
 pick()
 if($('#bank-series'))$('#bank-series').oninput=charts
 $('#frequency').oninput=$('#series').oninput=$('#range').oninput=charts
 for(const el of all('.grid')){
  let g=JSON.parse(el.dataset.grid),p=JSON.parse(el.dataset.params)
  el.innerHTML=zh(g.x)+'<input type="number" step="any" value="'+g.xs[2]+'">'+zh(g.y)+'<input type="number" step="any" value="'+g.ys[2]+'"><div class="scroll"></div>'
  function draw(){
   const [a,b]=[...el.querySelectorAll('input')].map(i=>i.valueAsNumber)
   const xs=g.x==='revenue_growth'?g.xs.map(i=>a+i):[.8,.9,1,1.1,1.2].map(i=>a*i)
   let html='<table><tr><th>'+zh(g.y)+' ↓</th>'+xs.map(v=>'<th>'+v.toFixed(3)+'</th>').join('')+'</tr>'
   g.ys.forEach((_,j)=>{
    const y=b*(8+j)/10
    html+='<tr><th scope="row" data-raw="'+y+'">'+y.toFixed(3)+'</th>'
    xs.forEach(x=>{
     let v=x*y
     if(g.x==='revenue_growth')v=p.revenue*(1+x)*y/1e8
     if(g.x==='roe')v=p.bps*(x-p.g)/(y-p.g)
     if(g.x==='g'){
      const key=el.closest('.model').dataset.id
      let cf=p[key],pv=0,stages=p.stages||Array(5).fill(p.growth)
      stages.forEach((rate,i)=>{cf*=1+rate;pv+=cf/(1+y)**(i+1)})
      v=pv+cf*(p.exit_multiple??((1+x)/(y-x)))/(1+y)**stages.length
      if(key==='fcff')v+=p.non_operating-p.net_debt-p.minority-(p.dividends_payable??0)
      if(!['ddm','dividend_reference'].includes(key))v/=p.shares
     }
     const ok=Number.isFinite(v)&&(g.x==='revenue_growth'?x>-1&&y<=1:v>0&&y>0&&(g.x==='g'?x>-1&&(x<y||p.exit_multiple):g.x==='roe'?y>p.g&&x>p.g:x>0))
     html+='<td data-raw="'+(ok?v:"")+'" style="background:rgba(31,178,148,'+(ok?Math.min(.65,Math.abs(v/(g.values[2][2]||1))*.27):0)+')">'+(ok?v.toFixed(2):'无效')+'</td>'
    })
    html+='</tr>'
   })
   el.lastElementChild.innerHTML=html+'</table>'
  }
  el.oninput=draw;draw()
 }
}
tab()
async function manual(){
 const tasks=JSON.parse($('#manual').dataset.tasks)
 const url=new URL('research.html',location.href).href
 const [prompt,data]=await Promise.all(['prompt.txt','research.json'].map(async name=>{
  const response=await fetch(name,{cache:'no-store'})
  if(!response.ok)throw Error(name)
  return response.text()
 }))
 const snapshot=JSON.parse(data)
 let merged,blob
 function refresh(){
  const lines=prompt.trimEnd().split('\n')
  lines[3]=url;lines[lines.length-1]=tasks[$('#task').value]
  const text=lines.join('\n')+'\n'+$('#custom').value
  $('#preview').value=text
  const compact=$('#compact').checked
  const {financial_statements,valuation_history,financial_metrics,...rest}=snapshot
  merged=text+'\n'+(compact?'精简资料，已省略报表和历史，仅含最近四期指标\n'+JSON.stringify({...rest,financial_metrics:financial_metrics.slice(0,4)}):data)
  const size=new Blob([merged]).size
  $('#size').textContent=size+' bytes · 约 '+Math.ceil(size/3)+' tokens（估计）'
  if(blob)URL.revokeObjectURL(blob)
  $('#txt').href=blob=URL.createObjectURL(new Blob([text],{type:'text/plain'}))
 }
 for(const id of ['task','compact','custom'])$('#'+id).oninput=refresh
 refresh()
 for(const id of ['copy','merge','link'])$('#'+id).onclick=async()=>{
  try{await navigator.clipboard.writeText(id==='copy'?$('#preview').value:id==='link'?url:merged);$('#feedback').textContent='复制成功'}
  catch{$('#feedback').textContent='浏览器不允许复制，请下载文件。'}
 }
 const api=$('#manual').dataset.api
 if(api)for(const id of ['request','previous'])$('#'+id).onclick=async()=>{
  $('#answer').textContent='处理中…'
  try{
   const r=await fetch(api+'/research',{method:'POST',redirect:'error',headers:{Authorization:'Bearer '+$('#token').value,'Content-Type':'application/json'},body:JSON.stringify({symbol:snapshot.company.symbol,snapshot_id:snapshot.source_snapshot_id||snapshot.snapshot_id,task:$('#task').value,custom:$('#custom').value,history:id==='previous'})})
   if(!r.ok)throw Error(r.status)
   $('#answer').textContent=JSON.stringify(await r.json(),null,2)
  }catch{$('#answer').textContent='请求失败，请检查服务、授权、预算和快照版本。'}
 }
}
if($('#manual'))manual().catch(()=>$('#feedback').textContent='资料读取失败，请通过 HTTP 服务访问。')
if($('#pool')){
 const pool=$('#pool'),rows=[...pool.children]
 $('#rank').onchange=e=>pool.closest('table').dispatchEvent(new CustomEvent('rank',{detail:({score:3,mos:8,roic:9,yield:10})[e.target.value]}))
 function screen(){
  const query=$('#pool-search').value.trim().toLowerCase()
  for(const row of rows){
   const d=row.dataset,cap=Number(d.capex),gross=Number(d.gross)
   row.hidden=!!(!row.querySelector('summary').textContent.toLowerCase().includes(query)||($('#verified').checked&&d.verified!=='1')||($('#sector').value&&d.industry!==$('#sector').value)
    ||($('#gross').value&&!(gross*100>=Number($('#gross').value)))
    ||($('#capex').value&&!(cap*100<=Number($('#capex').value)))
    ||($('#cycle').checked&&d.risk.includes('cyclical'))
    ||($('#heavy').checked&&(d.risk.includes('heavy')||!(cap<=Number($('#pool').dataset.threshold))))
    ||($('#special').checked&&d.status==='SPECIAL_CATEGORY')
    ||($('#passed').checked&&d.status!=='PASS'))
  }

  $('#hits').textContent=rows.filter(r=>!r.hidden).length+' 家'
 }
 $('#controls').oninput=screen
 screen()
}

$('#sort')?.addEventListener('change',e=>{
 const i={mos:3,roe:10}[e.target.value]
 if(i)document.querySelector('.overview table')?.dispatchEvent(new CustomEvent('rank',{detail:i}))
})
