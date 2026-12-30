(() => {
 const el = key => document.getElementById('op-'+key)
 const read = key => JSON.parse(el(key)?.textContent || 'null')
 const op=read('data'), pool=read('pool').filter(r=>!op || (r.industry===op.industry && (r.kind==='累计')===op.bank))
 const columns={total:'正式综合',beta_total:'Beta 参考分',beta_coverage:'Beta 权重覆盖',quality:'经营质量',price:'估值吸引力',old:'旧筛选',core:'Core EBIT',core_da:'Core EBITDA',nopat:'Core NOPAT',basis:'EV 口径',ebitda_yield:'核心 EBITDA 收益率',ebit_yield:'核心 EBIT 收益率',nopat_yield:'核心 NOPAT 收益率',fcff_yield:'企业自由现金流收益率',roic:'核心 ROIC',net_ratio:'超额净现金率',nwc_ratio:'净营运资本率',ccc:'现金转换天数',coverage:'权重覆盖率'}
 const profits={ebit:'标准 EBIT',ebitda:'标准 EBITDA',core:'Core EBIT',core_da:'Core EBITDA'}
 const labels={broker_profit:"券商归母净利润",broker_roe_pct:"加权 ROE（%）",...read('names'),...columns,...profits,NETPROFIT:'合并净利润',interest_cover:'利息保障倍数',da:'损益折旧摊销',operating_da:'核心折旧摊销',subtotal:'收入减成本、销管研及附加税小计',other_cost:'减其他正常经营成本',recurring:'加经常性经营收益',reconstruction:'自上而下重构',gap:'无法解释差额',market:'普通股市值',debt:'＋ 有息负债',minority:'＋ 少数股东权益价值',preferred:'＋ 优先资本',gross:'扣现金前价值',excess:'− 超额现金',nonop:'− 其他非经营资产',ev:'经营性企业价值',traditional:'减货币资金后 EV',basic:'减现金等价物后 EV',net:'基础净现金',excess_net:'超额净现金',cash_gap:'货币资金与等价物差',asset_ratio:'非经营资产率',leverage:'有息负债倍数',net_leverage:'净债务倍数',capital:'投入资本',capital_gap:'资本桥接差额',nopat:'核心税后经营利润',fcf:'简单自由现金流',fcff:'正常化企业自由现金流',fcfe:'正常化股权自由现金流',owner:'所有者收益参考',lease_cash_fcf:'付租赁本息后自由现金流',conversion:'经营现金流 / 合并净利润',burden:'资本开支 / 经营现金流',capex_da:'资本开支 / 折旧摊销',capex_ebitda:'资本开支 / EBITDA',fcf_conversion:'FCF / 核心 EBITDA',fcf_nopat:'FCF / 核心 NOPAT',nwc:'经营净营运资本',nwc_delta:'营运资本同比增量',nwc_growth:'营运资本增量 / 收入增量',ar_ratio:'应收收入比',ap_ratio:'应付成本比',contract_ratio:'合同负债收入比',dso:'应收天数',dio:'存货天数',dpo:'应付天数',incremental:'增量资本回报率',spread:'资本回报率减加权资本成本',tangible_roic:'扣商誉回报率',turnover:'资本周转率',liquidity:'流动比率',sales_growth:'收入同比',core_growth:'核心利润同比',fcf_growth:'自由现金流同比',volatility:'核心利润率波动',cash_pe:'除现金市盈率',owner_yield:'归母所有者收益率',ordinary_roe:'普通股权益回报率',nim_pct:'净息差 %',npl_pct:'不良率 %',roa_pct:'总资产收益率 %',cost_income_pct:'成本收入比 %',coverage_pct:'拨备覆盖率 %',capital_pct:'资本充足率 %',credit_cost_pct:'信用成本 %',payout:'派息率估计',pe_ttm:'滚动市盈率',pb:'市净率',rim_upside:'剩余收益相对溢价',profit_growth:'普通股利润同比'}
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
     row.forEach(v=>node(line,'td',fmt(v)))
   }
   return t
 }
 const mode=el('mode')
 const basisNames={basic:'Basic EV',estimated:'Estimated Operating EV',verified:'Verified Operating EV'}
 const refKeys={ebit:'ebit',ebitda:'ebitda',core:'core',core_da:'core_da',nopat:'core_nopat',roic:'core_roic',core_margin:'core_margin',core_da_margin:'core_da_margin'}
 for(const name of ['ebit','ebitda','nopat']){
   for(const suffix of ['_yield','_multiple'])refKeys[name+suffix]='selected_'+name+suffix
   columns[name+'_multiple']=labels[name+'_multiple']
 }
 function metric(r,key){
   const ref=refKeys[key]
   if(!ref||!r.beta)return {value:r[key]}
   const da=key.startsWith('core_da')||key.startsWith('ebitda')
   const status=r.status[['ebit','ebitda'].includes(key)?key:da?'core_da':'core']
   const ratio=ref.startsWith('selected_')
   const strict=mode.value!=='ref'&&status==='VERIFIED'&&r[key]!=null&&(!ratio||r.ev_tiers?.verified[key]!=null)
   const value=strict?r[key]:mode.value==='strict'?null:r.beta[ref]
   const formal=strict||mode.value==='strict'
   const date=formal?r.period:da?r.beta[key==='ebitda'?'ebitda_period':'core_da_period']:r.period
   const basis=ratio?basisNames[formal?'verified':r.beta[key.split('_')[0]+'_basis']]:null
   return {value,date,basis,formal,status:value==null?'UNAVAILABLE':strict?'VERIFIED':r.beta.status[ref]||'PARTIAL'}
 }
 function selected(row){
   if(!row.beta)return row
   const r={...row}
   for(const k in refKeys)r[k]=metric(row,k).value
   r.basis=[...new Set(['ebit','ebitda','nopat'].map(k=>metric(row,k+'_yield')).filter(x=>x.value!=null).map(x=>x.basis))].join(' / ')||null
   return r
 }
 const checks={}
 let sort='total', direction=-1
 for(const [k,label] of Object.entries(columns)){
   const wrap=node(el('options'),'label')
   const input=checks[k]=node(wrap,'input')
   input.type='checkbox'
   input.checked=['total','beta_total','beta_coverage','quality','price','basis','ebit_yield','ebitda_yield','nopat_yield','coverage'].includes(k)
   wrap.append(label+'　')
   if(k!=='basis')node(el('filter'),'option',label).value=k
 }
 function draw(){
   const keys=Object.keys(columns).filter(k=>checks[k].checked&&!(mode?.value==='strict'&&k.startsWith('beta_'))&&!(mode?.value==='ref'&&['total','price','quality','coverage'].includes(k)))
   const filter=el('filter').value
   const rows=pool.map(selected).filter(r=>['min','max'].every(k=>!el(k).value || (r[filter]!=null && (k==='min'?r[filter]>=+el(k).value:r[filter]<=+el(k).value))))
   rows.sort((a,b)=>a[sort]==null?Number(b[sort]!=null):b[sort]==null?-1:direction*(sort==='basis'?a[sort].localeCompare(b[sort]):a[sort]-b[sort]))
   el('table').replaceChildren()
   const t=table(el('table'),['公司',...keys.map(k=>columns[k])],rows.map(r=>['',...keys.map(k=>r[k])]))
   keys.forEach((k,i)=>{
     const h=t.rows[0].cells[i+1]
     h.textContent=''
     node(h,'button',columns[k]+(sort===k?(direction===1?' ↑':' ↓'):'')).onclick=()=>{direction=k===sort?-direction:-1;sort=k;draw()}
   })
   rows.forEach((r,i)=>node(t.rows[i+1].cells[0],'a',r.name).href=(op?'../':'stocks/')+r.symbol.replace(':','-')+'/#operating')
 }
 for(const k of ['options','filter','min','max'])el(k).oninput=draw
 if(mode)mode.onchange=()=>{
   sort=mode.value==='ref'?'beta_total':'total'
   direction=-1
   draw()
   if(!op||!op.rows.length)return
   el('formal').hidden=mode.value==='ref'
   el('reference').hidden=mode.value==='strict'
   show()
 }
 draw()
 if(!op)return
 if(!op.rows.length){node(el('bridge'),'p','尚无可用的合并财报');return}
 const report=el('report'),a=op.latest
 const grades=Object.entries(op.details).sort((a,b)=>b[1].score-a[1].score)
 table(el('grades'),['指标','当前值','子分','权重','同行中位数','历史分位'],grades.map(([k,v])=>[labels[k],a[k],v.score,v.weight,v.peer,v.factors.history]))
 node(el('grades'),'p','缺失或待核 · '+op.missing.map(k=>labels[k]||k).join('、'))
 node(report,'p','相对优势 · '+(grades.filter(([,v])=>v.score>=70).slice(0,3).map(([k])=>labels[k]+' '+fmt(a[k])).join('，')||'证据不足'))
 node(report,'p','重点风险 · '+(op.risks.slice(0,3).join('，')||'当前样本未触发规则，仍需核实'))
 if(op.risks.length>3)node(report,'p',op.risks.slice(3).join('，'))
 for(const k of op.bank?['ordinary_roe','nim_pct','capital_pct','sales_growth']:['core_margin','conversion','fcf','roic','ccc','liquidity','sales_growth','fcf_growth']){
   if(a[k]!=null)node(report,'span',labels[k]+' '+fmt(a[k])+'　')
 }
 const keys=op.bank?Object.keys(labels).filter(k=>k in a && typeof a[k]==='number'):[...Object.keys(profits),'nopat','ebit_yield','ebitda_yield','nopat_yield','fcf','NETCASH_OPERATE','TOTAL_OPERATE_INCOME','CONSTRUCT_LONG_ASSET','ccc','roic']
 for(const k of keys)node(el('series'),'option',labels[k]).value=k
 function show(){
   const r=op.rows[+el('period').value], k=el('series').value
   const hist=op.rows.filter(t=>t.kind===r.kind).reverse()
   const vs=hist.map(t=>metric(t,k).value).filter(v=>v!=null)
   const chart=el('chart')
   chart.replaceChildren()
   const max=Math.max(...vs,0),min=Math.min(...vs,0),range=max-min||1
   const bars=node(chart,'div')
   bars.className='op-bars'
   for(const t of hist){
     const b=node(bars,'button')
     const m=metric(t,k), v=m.value
     b.title=[t.period,fmt(v),m.status,m.date,m.basis].filter(Boolean).join(' · ')
     b.setAttribute('aria-label',b.title)
     b.onclick=()=>{el('period').value=op.rows.indexOf(t);show()}
     const fill=node(b,'span')
     fill.style.cssText='bottom:'+((Math.min(v||0,0)-min)/range*100)+'%;height:'+(Math.abs(v||0)/range*100)+'%;background:var('+(v<0?'--gold':'--a')+')'
   }
   node(chart,'small',hist[0].period+' 至 '+hist.at(-1).period+' · '+labels[k]+' '+fmt(metric(r,k).value)+' · '+(metric(r,k).status||'')+' · 空位无值或为零')
   const box=el('bridge')
   box.replaceChildren()
   if(op.bank){table(box,['金融专用指标','值'],keys.map(k=>[labels[k],r[k]]));return}
   const b=r.beta
   const p=r.period, end=b.core_da_period
   const matched=op.rows.find(t=>t.kind===r.kind&&t.period===end)
   const yearStart=(Number(p.slice(0,4))-1)+p.slice(4)
   const evDate=(r.market!=null&&op.market_date||'无当时行情')+' / 期末 '+p
   node(box,'h3','核心经营利润 · 元')
   const display=[
     ['标准 EBIT','ebit','利润总额 + 费用化利息'],
     ['标准 EBITDA','ebitda','同期 EBIT + 折摊'],
     ['Core EBIT','core','标准 EBIT + 有符号调整'],
     ['Core EBITDA','core_da','同期 Core EBIT + 核心折摊','同期 Core EBIT + 参考折摊'],
     ['Core NOPAT','nopat','核心 EBIT × (1 − 审核正常税率)','核心 EBIT × (1 − 同期有效税率 '+fmt(b.tax_rate)+')'],
     ['核心 EBIT 利润率','core_margin','Core EBIT / 收入'],
     ['核心 EBITDA 利润率','core_da_margin','Core EBITDA / 同期收入']
   ]
   if(r.kind==='TTM'){
     display.push(['核心 ROIC','roic','Core NOPAT / 平均投入资本','Core NOPAT / 平均资本，参考资本按权益减基础净现金'])
     for(const [label,key] of [['Core EBIT','ebit'],['Core EBITDA','ebitda'],['Core NOPAT','nopat']]){
       display.push([label+' / EV',key+'_yield'],[label+' 倍数',key+'_multiple'])
     }
   }
   const summary=table(box,['指标','值','状态','分子截止','分母截止','公式或前提'],display.map(([label,key,formula,reference])=>{
     const m=metric(r,key)
     const den=key.endsWith('_margin')?m.date:key==='roic'?yearStart+' 至 '+p:formula?null:evDate
     const dates=key.endsWith('_multiple')?[den,m.date]:[m.date,den]
     return [label,m.value,m.status,...dates,m.basis||(m.formal?formula:reference||formula)||'无可用 EV']
   }))
   summary.id='op-core'
   if(r.ev_tiers){
     const rows=[]
     for(const [name,tier] of Object.entries(r.ev_tiers)){
       if(mode.value==='strict'&&name!=='verified'||mode.value==='ref'&&name==='verified')continue
       rows.push([basisNames[name],tier.value,tier.status,...['ebit','ebitda','nopat'].flatMap(key=>[tier[key+'_yield'],tier[key+'_multiple']])])
     }
     table(box,['EV 口径','金额','EV 质量','Core EBIT / EV','倍数','Core EBITDA / EV','倍数','Core NOPAT / EV','倍数'],rows).id='op-ev'
     if(mode.value!=='strict'){
       node(box,'p',(b.ev_blockers.length?(b.basic==null?'无可用 EV · ':'回退 Basic EV · ')+b.ev_blockers.join('、'):'估算 Operating EV = Basic EV + 经营储备')+'。参考收益率为 PARTIAL。非正 EV 不计算收益率。')
       node(box,'p',b.ev_assumptions.join(''))
       table(box,['期末资本及储备依据','金额（元）'],Object.entries(b.capital_inputs).map(([key,v])=>[key==='reserve'?'必要经营储备':labels[key]||key,v]))
     }
   }
   if(mode.value!=='strict'){
   for(const t of new Set([r,matched].filter(Boolean))){
     const v=t.beta
     node(box,'h4',t.period+' '+t.kind+' · 参考调整桥（PARTIAL）')
     table(box,['标准 EBIT','非经营调整','一次性调整','Core EBIT','同期折摊假设','Core EBITDA','成本法重构','桥接减重构'],[[v.ebit,v.nonoperating,v.one_off,v.core,v.da_period===t.period?v.da:null,v.core_da_period===t.period?v.core_da:null,v.reconstruction,v.gap]])
     if(v.core_da_period===t.period)node(box,'p','其中使用权折旧 '+fmt(v.da_parts.USERIGHT_ASSET_AMORTIZE)+' 元，占同期折摊 '+(v.rou_share==null?'待核':fmt(100*v.rou_share)+'%'))
     node(box,'p',v.pending.join('。'))
     const detail=node(box,'details')
     node(detail,'summary','逐项调整与证据 · '+v.adjustments.length+' 行')
     table(detail,['确认期','原科目','原金额','权重','调整贡献','分类','披露日','公告','页','依据'],v.adjustments.map(a=>[a.period,a.label,a.amount,a.weight,a.effect,a.category,a.published,a.id,a.page,a.reason]))
     for(const a of v.adjustments){
       const link=node(detail,'a',a.source+' · '+a.excerpt+' · '+a.status+' · '+a.sha256)
       link.href=a.url+(a.page?'#page='+a.page:'')
       node(detail,'br')
     }
     node(detail,'p','收入扣除成本、销管研和税金附加 '+fmt(t.subtotal)+'，加下列保留损益。缺项不作零值。')
     node(detail,'p','其他财务损益（费用化利息 − 利息收入 − 财务费用） '+fmt(v.reconstruction_parts?.其他财务损益)+'。联营及合营收益 '+fmt(v.joint_income)+'，若另行剥离则为 '+fmt(v.ex_joint_scenario)+'，仅作敏感性分析。')
     for(const period of Object.keys(t.terms)){
       const doc=op.raw[period]?.document
       for(const i of doc?.items||[])if(['FIN_INTEREST_COST','FIN_FEE_COST','FX_RESULT','OTHER_FIN_RESULT','SPECIAL_GRANTS','VAT_CREDIT'].includes(i.field)){
         node(detail,'a',period+' · '+i.label+' '+fmt(i.value)+' · '+doc.published+' 第 '+i.page+' 页 · '+i.status).href=doc.url+'#page='+i.page
         node(detail,'br')
       }
     }
     table(detail,['科目','原行金额','重构保留'],Object.entries(v.retained).map(([k,val])=>[labels[k]||k,val,v.reconstruction_parts?.[k]]))
   }
   node(box,'small','参考折摊假定现金流补充表互斥项均费用化并归核心，资本化、非经营资产及存货归属待核。含使用权折旧，EV 按已列租赁债务，未再扣租赁现金。税率未剔除特殊税效。无同期折摊或利息时不拼接。')
   node(box,'h3','Beta 参考口径 · 元')
   const metrics={ebit:'标准 EBIT',da:'现金流折摊',ebitda:'参考 EBITDA',fcf:'基础 FCF',trading:'交易性金融资产'}
   if(r.kind==='TTM')Object.assign(metrics,{debt:'已列融资负债',net:'基础净现金',traditional:'传统 EV',basic:'基础 EV',nwc:'基础 NWC',ebit_yield:'EBIT / 基础 EV',ebitda_yield:'参考 EBITDA / 基础 EV'})
   if(r.kind==='TTM'){
     Object.assign(metrics,{ev_ebit:'基础 EV / EBIT',ev_ebitda:'基础 EV / 参考 EBITDA',interest_cover:'标准利息保障倍数',nopat:'参考税后经营利润',roic:'参考投入资本回报率',turnover:'参考投入资本周转率'})
     node(box,'p','行情日 '+(op.market_date&&r.market!=null?op.market_date:'无当时行情')+' · 资产负债表 '+r.period+' · 金额单位元')
     node(box,'small','参考税后经营利润按标准 EBIT ×（1 − 同期所得税费用 / 利润总额）估算。参考投入资本为权益合计减基础净现金，回报率与周转率分别用税后经营利润、收入除以同期首尾平均投入资本。')
   }
   const formulas={da:'现金流补充资料互斥折摊项目之和',ebitda:'同期 EBIT + 现金流折摊',ebit:'利润总额 + 费用化利息',interest_cover:'标准 EBIT / 利息费用',net:'现金等价物余额 − 已列融资负债',fcf:'经营净现金 − 资本开支',basic:'市值 + 已列融资负债 + 少数及优先资本 − 现金等价物余额',trading:'期末余额，核对两种接口列名'}
   const gaps={da:'折摊分项不足或勾稽冲突',ebitda:'同期 EBIT 或折摊不足',ebit:'累计利息或利润勾稽不足',trading:'两列缺失或冲突',roic:'税率或首尾投入资本不全',turnover:'收入或首尾投入资本不全',interest_cover:'利息非正或缺项'}
   table(box,['指标','数值','财务截止','更新频率','披露日','状态','来源','公式或缺口'],Object.entries(metrics).map(([key,label])=>{
     const earnings=key.includes('ebitda')?'ebitda':key
     const p=b[earnings+'_period']||r.period
     const stock=['trading','debt','net','basic','traditional','nwc'].includes(key)
     const dates=stock?[p]:Object.keys(b[earnings+'_terms']||r.terms)
     const pdf=dates.some(t=>Object.values(op.raw[t]?.sources||{}).some(x=>x.startsWith('PDF')&&x.includes('ESTIMATED')))
     const freq=b.frequency?.[earnings]||(r.kind==='年度'?'年度':'季度')
     return [label,b[key],b[key]==null?null:p,freq,dates.map(t=>b.disclosed?.[t]||op.raw[t]?.document?.published||op.raw[t]?.published).filter(Boolean).sort().at(-1),b.status[key],pdf?'API + PDF':dates.some(t=>op.raw[t]?.document?.items.some(i=>i.status==='MATCHED'&&(/折旧|摊销/.test(i.label)&&['da','ebitda'].includes(earnings)||i.field==='FE_INTEREST_EXPENSE'&&earnings==='ebit'||i.field==='TRADE_FINASSET_NOTFVTPL'&&key==='trading')))?'API · PDF 核对':'API',b[key]==null?(gaps[key]||'所需现金、资本、行情或收益不全'):formulas[key]||label]
   }))
   if(b.matched_ebit!=null)node(box,'p','参考 EBITDA 采用 '+b.ebitda_period+' 同期 EBIT '+fmt(b.matched_ebit))
   for(const p of new Set([...Object.keys(b.da_terms||{}),...Object.keys(b.ebitda_terms||{})])){
     const doc=op.raw[p]?.document
     if(!doc)continue
     const pages=[...new Set(doc.items.filter(i=>/折旧|摊销/.test(i.label)).map(i=>i.page))]
     node(box,'a',p+' · '+doc.published+' '+(pages.length?'折摊第 '+pages.join('、')+' 页':'财报原文')+'　').href=doc.url
   }
   for(const assumption of b.assumptions)node(box,'p',assumption)
   if(r.kind==='TTM'){
     node(box,'small','基础净现金扣已列融资负债。传统 EV 扣货币资金，基础 EV 扣现金及等价物。未列行不代表零。')
     for(const [title,list] of [['融资未纳入',b.omitted_debt],['营运资本未纳入',b.omitted_nwc]])if(list.length)node(box,'p',title+' · '+list.map(k=>labels[k]||k).join('、'))
   }
   }
   if(mode.value==='ref')return
   node(box,'h3','严格口径')
   table(box,['合并桥接','金额','状态'],['PARENT_NETPROFIT','MINORITY_INTEREST','NETPROFIT','INCOME_TAX','TOTAL_PROFIT','FE_INTEREST_EXPENSE','ebit','da','ebitda','core','subtotal','other_cost','recurring','reconstruction','gap','operating_da','core_da'].map(k=>[labels[k],r[k],r.status[k]]))
   node(box,'p',[...r.issues,'费用化利息、调整范围、损益折旧和现金支配权未经复核时，相关指标保留待核或缺失。'].join(' · '))
   if(!r.status || r.status.core==='UNAVAILABLE')node(box,'p','核心利润缺口 · '+(r.INVEST_INCOME==null?'投资收益不全；':'')+'非经营资产及其损益、一次性项目或合并范围未完成勾稽。')
   if(r.kind==='TTM' && r.ev==null)node(box,'p','经营价值缺口 · 需要核查可支配现金、必要储备、融资负债、优先资本以及剥离资产清单。')
   if(r.book_proxy)node(box,'p','少数权益采用账面估计')
   for(const [p,w] of Object.entries(r.terms)){
     const raw=op.raw[p], d=op.bridge[p], rev=op.reviews[p]
     const fold=node(box,'details')
     node(fold,'summary',(w>0?'＋':'−')+p+' 累计 · 最近披露 '+(raw?.published||'缺失'))
     if(!d)continue
     const doc=raw.document
     if(doc){
       node(fold,'a',doc.title+' · '+doc.published+' · '+doc.version).href=doc.url
       node(fold,'p','PDF SHA-256 '+doc.sha256+' · MATCHED 仅表示与接口金额相符，附注分类待核')
       table(fold,['页','报表','原科目','元','核对'],doc.items.map(i=>[i.page,i.section,i.label,i.value,i.status]))
     }
     for(const [field,source] of Object.entries(raw.sources))node(fold,'p',(labels[field]||field)+' · 参考来源 '+source)
     for(const [field,reason] of Object.entries(rev.confirmed_zero||{}))node(fold,'p',field+' · 确认为零 · '+reason)
     if(rev.combined_ex_rou)node(fold,'p','已入损益的合并折摊（不含使用权资产） '+fmt(rev.da?.combined_ex_rou)+' · 核心 '+fmt(rev.core_da?.combined_ex_rou))
     node(fold,'p',(d.review||'待核')+' '+(rev.evidence||'')+' '+(rev.assumption||''))
     for(const e of d.events)node(fold,'p',[e.report_period,e.accounting_item,e.affected_asset,fmt(e.pretax_amount),e.review_status,e.justification,e.source_url].join(' · '))
     for(const e of d.applied)node(fold,'p',[e.field,e.kind,'损益 '+fmt(e.effect),'调整 '+fmt(-e.effect),e.reason,e.source,e.status].join(' · '))
     table(fold,['原始科目','字段','金额','来源或缺口','核实损益折摊','其中核心'],Object.keys(d).filter(k=>/^[A-Z_0-9]+$/.test(k)).map(k=>[labels[k],k,d[k],raw.absent.includes(k)?'接口未列':!raw.fields[k]?'未采集':d[k]==null?'返回 null':d[k]===0?'明确零值 · '+raw.fields[k]:raw.fields[k],rev.da?.[k],rev.core_da?.[k]]))
   }
   table(box,['严格经营价值与效率','值'],Object.keys(labels).filter(k=>k in r && !(k in profits) && !/^[A-Z_]+$/.test(k)).map(k=>[labels[k],r[k]]))
 }
 el('series').onchange=el('period').onchange=show
 show()
})()
