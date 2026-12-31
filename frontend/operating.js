(() => {
 const el = key => document.getElementById('op-'+key)
 const read = key => JSON.parse(el(key)?.textContent || 'null')
 const op=read('data'), pool=read('pool').filter(r=>!op || (r.industry===op.industry && (r.kind==='累计')===op.bank))
 const columns={total:'综合经营评分',quality:'经营质量',price:'估值吸引力',absolute:'绝对经营质量',relative:'行业相对',safety:'财务安全',growth:'成长稳定',old:'旧版完整分',core:'Core EBIT',core_da:'Core EBITDA',nopat:'Core NOPAT',ebitda_yield:'核心 EBITDA 收益率',ebit_yield:'核心 EBIT 收益率',nopat_yield:'核心 NOPAT 收益率',fcff_yield:'企业自由现金流收益率',roic:'核心 ROIC',net_ratio:'超额净现金率',nwc_ratio:'净营运资本率',ccc:'现金转换天数',coverage:'权重覆盖率'}
 const profits={ebit:'标准 EBIT',ebitda:'标准 EBITDA',core:'Core EBIT',core_da:'Core EBITDA'}
 const labels={gross_margin:"毛利率",net_margin:"净利率",capex_sales:"资本开支率",debt_ratio:"有息负债率",rd_return:"核心利润 / 研发费用",broker_profit:"券商归母净利润",broker_roe_pct:"加权 ROE（%）",...read('names'),...columns,...profits,NETPROFIT:'合并净利润',interest_cover:'利息保障倍数',da:'损益折旧摊销',operating_da:'核心折旧摊销',subtotal:'收入减成本、销管研及附加税小计',other_cost:'减其他正常经营成本',recurring:'加经常性经营收益',reconstruction:'自上而下重构',gap:'无法解释差额',market:'普通股市值',debt:'＋ 有息负债',minority:'＋ 少数股东权益价值',preferred:'＋ 优先资本',gross:'扣现金前价值',excess:'− 超额现金',nonop:'− 其他非经营资产',ev:'经营性企业价值',traditional:'减货币资金后 EV',basic:'减现金等价物后 EV',net:'基础净现金',excess_net:'超额净现金',cash_gap:'货币资金与等价物差',asset_ratio:'非经营资产率',leverage:'有息负债倍数',net_leverage:'净债务倍数',capital:'投入资本',capital_gap:'资本桥接差额',nopat:'核心税后经营利润',fcf:'简单自由现金流',fcff:'正常化企业自由现金流',fcfe:'正常化股权自由现金流',owner:'所有者收益参考',lease_cash_fcf:'付租赁本息后自由现金流',conversion:'经营现金流 / 合并净利润',burden:'资本开支 / 经营现金流',capex_da:'资本开支 / 折旧摊销',capex_ebitda:'资本开支 / EBITDA',fcf_conversion:'FCF / 核心 EBITDA',fcf_nopat:'FCF / 核心 NOPAT',nwc:'经营净营运资本',nwc_delta:'营运资本同比增量',nwc_growth:'营运资本增量 / 收入增量',ar_ratio:'应收收入比',ap_ratio:'应付成本比',contract_ratio:'合同负债收入比',dso:'应收天数',dio:'存货天数',dpo:'应付天数',incremental:'增量资本回报率',spread:'资本回报率减加权资本成本',tangible_roic:'扣商誉回报率',turnover:'资本周转率',liquidity:'流动比率',sales_growth:'收入同比',core_growth:'核心利润同比',fcf_growth:'自由现金流同比',volatility:'核心利润率波动',cash_pe:'除现金市盈率',owner_yield:'归母所有者收益率',ordinary_roe:'普通股权益回报率',nim_pct:'净息差 %',npl_pct:'不良率 %',roa_pct:'总资产收益率 %',cost_income_pct:'成本收入比 %',coverage_pct:'拨备覆盖率 %',capital_pct:'资本充足率 %',credit_cost_pct:'信用成本 %',payout:'派息率估计',pe_ttm:'滚动市盈率',pb:'市净率',rim_upside:'剩余收益相对溢价',profit_growth:'普通股利润同比'}
 for(const k of ['ebit','ebitda','nopat','fcff']) labels[k+'_multiple']=k.toUpperCase()+' 核心倍数'
 for(const k of [...Object.keys(profits),'nopat','fcf','owner']) labels[k+'_margin']=labels[k]+' / 收入'
 const fmt=v=>v==null?'—':typeof v==='number'?v.toLocaleString('zh-CN',{maximumFractionDigits:Math.abs(v)>1e4?2:5}):String(v)
 function node(parent,tag,text){
   const n=document.createElement(tag)
   if(text!=null)n.textContent=text
   parent.append(n)
   return n
 }
 function table(parent,head,rows){
   const t=node(node(parent,'div'),'table')
   t.parentNode.className='scroll'
   const tr=node(t,'tr')
   head.forEach(h=>node(tr,'th',h))
   for(const row of rows){
     const line=node(t,'tr')
     row.forEach(v=>{const c=node(line,'td',fmt(v));if(typeof v==='number')c.dataset.raw=v})
   }
   return t
 }
 Object.assign(labels,{ev:'Operating EV',basic:'Basic EV',net_ratio:'净金融资产率',net:'净金融资产',nonop:'可扣除金融资产',nopat:'Core NOPAT',gap_ratio:'差额 / 核心利润绝对值',owner:'所有者收益',fcff:'FCFF',ebit_yield:'Core EBIT / EV',ebitda_yield:'Core EBITDA / EV',nopat_yield:'Core NOPAT / EV',fcff_yield:'FCFF / EV',fcf_conversion:'FCF / EBITDA',average:'平均投入资本',maintenance:'维持性资本开支',da:'折旧摊销',ebit_multiple:'EV / Core EBIT',ebitda_multiple:'EV / Core EBITDA',nopat_multiple:'EV / Core NOPAT',fcff_multiple:'EV / FCFF',core_da_margin:'Core EBITDA 利润率',core_margin:'Core EBIT 利润率',tax_rate:'有效税率',difference:'净利润加所得税与利润总额差额'})
 const earnings=['ebit','ebitda','core','core_da','nopat']
 for(const k of earnings){
   labels[k+'_growth']=labels[k]+' 同比'
   labels[k+'_volatility']=labels[k]+' 利润率波动'
 }
 const metrics=[...earnings,'da','tax_rate','reconstruction','gap','gap_ratio','difference',...earnings.flatMap(k=>['_margin','_growth','_volatility'].map(s=>k+s)),...'ebit_yield ebitda_yield nopat_yield fcff_yield ebit_multiple ebitda_multiple nopat_multiple fcff_multiple roic incremental turnover nwc nwc_ratio net_ratio interest_cover leverage net_leverage fcf fcff fcf_conversion fcf_nopat capex_ebitda maintenance owner owner_margin fcf_margin conversion burden ccc dso dio dpo ar_ratio contract_ratio liquidity sales_growth fcf_growth'.split(' ')]
 const capital='market debt minority preferred gross basic nonop net ev capital average capital_gap'.split(' ')
 for(const k of [...metrics,...capital]) columns[k]=labels[k]||k
 function metric(r,k){
   const half=/^(da$|ebitda|core_da|leverage|net_leverage|fcf_conversion|capex_ebitda|maintenance|owner)/.test(k)
   const market=/(_yield|_multiple)$/.test(k)||['market','ev','basic','gross'].includes(k)
   const date=half?r.core_da_period:r.period
   return {value:r[k],date:[date,market&&r.market!=null?'行情 '+r.market_date:null,market&&half?'资产 '+r.period:null].filter(Boolean).join(' · ')}
 }
 const checks={}

 for(const [k,label] of Object.entries(columns)){
   const wrap=node(el('options'),'label')
   const input=checks[k]=node(wrap,'input')
   input.type='checkbox'
   input.checked=['total','quality','price','ebit_yield','ebitda_yield','nopat_yield','coverage'].includes(k)
   wrap.append(label+'　')
   node(el('filter'),'option',label).value=k
 }
 function draw(){
   const keys=Object.keys(columns).filter(k=>checks[k].checked)
   const filter=el('filter').value
   const rows=pool.filter(r=>['min','max'].every(k=>!el(k).value || (r[filter]!=null && (k==='min'?r[filter]>=+el(k).value:r[filter]<=+el(k).value))))
   el('table').replaceChildren()
   const t=table(el('table'),['公司',...keys.map(k=>columns[k])],rows.map(r=>['',...keys.map(k=>r[k])]))
   t.dataset.key='operating'
   t.dataset.default=keys.indexOf('total')+1
   rows.forEach((r,i)=>{
     const cells=t.rows[i+1].cells
     node(cells[0],'a',r.name).href=(op?'../':'stocks/')+r.symbol.replace(':','-')+'/#operating'
     keys.forEach((k,j)=>{
       if(['total','absolute','relative','growth','price','safety','quality'].includes(k)&&r[k]!=null)
         cells[j+1].textContent=r[k].toFixed(2)
     })
   })
 }
 for(const k of ['options','filter','min','max'])el(k).oninput=draw
 draw()
 if(!op)return
 if(!op.rows.length){node(el('bridge'),'p','尚无可用的合并财报');return}
 const report=el('report'),a=op.latest
 const grades=Object.entries(op.details).sort((a,b)=>b[1].score-a[1].score)
 table(el('grades'),['指标','当前值','子分','权重','同行中位数','历史分位'],grades.map(([k,v])=>[labels[k],a[k],v.score,v.weight,v.peer,v.factors.history]))
 node(el('grades'),'p','缺项 · '+op.missing.map(k=>(labels[k]||k)+" "+(a.missing_inputs?.[k]||(k==="risk_coverage_pct"?"缺净资本及风险资本准备合计":""))).join('、'))
 node(report,'p','相对优势 · '+(grades.filter(([,v])=>v.score>=70).slice(0,3).map(([k])=>labels[k]+' '+fmt(a[k])).join('，')||'证据不足'))
 node(report,'p','重点风险 · '+(op.risks.slice(0,3).join('，')||'当前样本未触发规则，仍需核实'))
 if(op.risks.length>3)node(report,'p',op.risks.slice(3).join('，'))
 for(const k of op.bank?['ordinary_roe','nim_pct','capital_pct','sales_growth']:['core_margin','conversion','fcf','roic','ccc','liquidity','sales_growth','fcf_growth']){
   if(a[k]!=null)node(report,'span',labels[k]+' '+fmt(a[k])+'　')
 }
 const keys=op.bank?Object.keys(labels).filter(k=>k in a && typeof a[k]==='number'):[...metrics,...capital]
 for(const k of keys)node(el('series'),'option',labels[k]).value=k
 function show(){
   const r=op.rows[+el('period').value], k=el('series').value
   const hist=op.rows.filter(t=>t.kind===r.kind).reverse()
   const half=/^(da$|ebitda|core_da|leverage|net_leverage|fcf_conversion|capex_ebitda|maintenance|owner)/.test(k)
   const money=[...capital,...earnings,'da','reconstruction','gap','difference','nwc','fcf','fcff','maintenance','owner','broker_profit']
   const unit=money.includes(k)?'元':k.endsWith('_pct')?'%':/^(ccc|dso|dio|dpo)$/.test(k)?'天':/(_multiple|leverage|interest_cover|turnover|liquidity|pe_ttm|pb|rd_return)$/.test(k)?'倍':'比率'
   const basis=capital.includes(k)?'报告期末':r.kind==='TTM'?(half?'季度观察 · 半年 TTM':'季度 TTM'):r.kind
   plot(el('chart'),hist.map(t=>({period:t.period,label:t.period.slice(0,7),v:t[k],note:'截止 '+metric(t,k).date,t})),['v'],{
     names:{v:labels[k]},unit,basis,select:({t})=>{el('period').value=op.rows.indexOf(t);show()}
   })
   const box=el('bridge')
   box.replaceChildren()
   if(op.bank){if(r.profit_basis)node(box,'p',r.profit_basis);table(box,['金融专用指标','值'],keys.map(k=>[labels[k],r[k]]));return}
   const names=read('names')||{}
   function display(list,id){
     const t=table(box,['项目','金额或比率','来源','数据截止 / 缺项'],list.map(key=>{
       const m=metric(r,key)
       const origin=key==='minority'?'财报原值':/^(core|nopat|da|ev|debt|nonop|net|fcff|owner|maintenance|capital|roic|incremental)/.test(key)||r.assumptions.length>1?'估算':'公式计算'
       return [labels[key]||key,m.value,m.value==null?'—':origin,m.value==null?r.missing_inputs?.[key]||'缺同期输入或分母无经济意义':m.date]
     }))
     t.id=id
     list.forEach((k,i)=>t.rows[i+1].dataset.key=k)
   }
   node(box,'h3','经营利润、效率与现金流')
   display(metrics,'op-core')
   const details=node(box,'details')
   node(details,'summary','损益调整与原始科目')
   table(details,['科目','报告期','原值','系数','调整','依据','出处'],r.adjustments.map(i=>[i.label,i.period,i.amount,i.weight,i.effect,i.reason,i.source+' '+i.id+(i.page?' p.'+i.page:'')]))
   table(details,['保留损益','财报原值'],Object.entries(r.retained).map(([k,v])=>[names[k]||k,v]))
   if(r.da_parts)table(details,['折摊分项 · '+r.core_da_period,'财报原值'],Object.entries(r.da_parts).map(([k,v])=>[names[k]||k,v]))
   if(r.reconstruction_parts)table(details,['利润重构保留项','金额'],Object.entries(r.reconstruction_parts).map(([k,v])=>[names[k]||k,v]))
   for(const msg of [...r.assumptions,...r.pending])node(details,'p',msg)
   if(r.kind!=='TTM')return
   node(box,'h3','经营性企业价值')
   display(capital,'op-ev')
   table(box,['金融资产扣除项','金额','依据'],Object.entries(r.deductions).map(([k,v])=>{
     const note=r.asset_notes[k]
     return [note?.label||names[k]||k,v,note?(r.period===note.period?'附注提取':'估算')+' · '+note.period+' p.'+note.page+' 占比 '+fmt(note.ratio):'财报原值 · '+r.period]
   }))
   for(const note of Object.values(r.asset_notes))node(box,'a',note.label+' ↗　').href=note.url+'#page='+note.page
   node(box,'p','未单列的融资及营运资本科目 · '+[...r.omitted_debt,...r.omitted_nwc].map(k=>names[k]||k).join('、'))
 }
 el('period').onchange=el('series').onchange=show
 let width=el('chart').clientWidth
 new ResizeObserver(()=>{
   const next=el('chart').clientWidth
   if(next&&next!==width){width=next;show()}
 }).observe(el('chart'))
 show()
})()
