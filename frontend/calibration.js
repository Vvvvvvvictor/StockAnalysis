(() => {
 const by=id=>document.getElementById(id), ok=Number.isFinite
 const fmt=(x,n=2)=>ok(x)?x.toFixed(n):'—', pct=x=>ok(x)?fmt(x*100)+'%':'—'
 const escape=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')
 function line(label,series){
   const points=Object.entries(series).filter(([,v])=>ok(v))
   if(!points.length)return ''
   const a=points.map(([,v])=>v),lo=Math.min(...a),hi=Math.max(...a)
   const xy=a.map((v,i)=>[10+480*i/Math.max(1,a.length-1),90-80*(v-lo)/(hi-lo||1)])
   return '<div><strong>'+label+'</strong><svg viewBox="0 0 500 100"><polyline stroke="#11857c" fill="none" stroke-width="2" points="'+xy.join(' ')+'"/>'+xy.map(([x,y],i)=>'<circle cx="'+x+'" cy="'+y+'" r="3" fill="#245476"><title>'+escape(points[i].join(' · '))+'</title></circle>').join('')+'</svg><small>'+points[0][0]+' — '+points.at(-1)[0]+'　范围 '+fmt(lo)+' 至 '+fmt(hi)+'</small></div>'
 }
 function fits(data){
   return Object.entries({TOTAL_OPERATE_INCOME:'营收',PARENT_NETPROFIT:'归母',MGJYXJJE:'每股经营现金流',earnings:'经常盈利',core:'Core EBIT',core_da:'Core EBITDA',nopat:'NOPAT',NETCASH_OPERATE:'经营现金流',fcf:'自由现金流',fcff:'FCFF'}).map(([k,name])=>{
     const t=data[k]
     if(!t)return ''
     return line(name+' · '+pct(t.growth)+' · '+t.model,t.series)+line(name+' · 拟合 / 持平基准',t.fitted)+line(name+' · 残差',t.residuals)
   }).join('')
 }
 if(by('fit-detail')){
   let request
   document.querySelectorAll('[data-sector]').forEach(row=>row.onclick=async()=>{
     const el=by('fit-detail')
     el.hidden=false
     el.textContent='读取行业参数…'
     el.scrollIntoView({block:'start'})
     try{
       request??=fetch('calibration.json').then(r=>r.json())
       const data=await request,name=row.dataset.sector,s=data.sectors[name],b=data.boards[s.board],w=b.windows['10']
       el.innerHTML='<h2>'+escape(name)+' · '+escape(s.board)+'</h2><p>增长、ROE、Ke 顺序贡献（倍） '+s.contributions.map(v=>fmt(v)).join(' / ')+'。现金转化单列，不重复加成。模型 '+b.model+'，板块 Beta '+fmt(b.beta)+'，采用 '+fmt(s.beta)+'。</p>'+
       '<p>企业年度 ROE 中位数的公司重抽样 95% 区间 '+b.roeCI.map(pct).join(' — ')+'。Ke −1 / 0 / +1 个百分点对应 PE '+s.sensitivity.map(x=>fmt(x)).join(' / ')+'</p><div class="fit-grid">'+fits(b.trends)+line('增长收敛 · 年',s.point.path||[])+line('年度 ROE',Object.fromEntries(Object.entries(b.history).map(([y,r])=>[y,r.roe])))+line('A 股月末 PE',b.pe)+line(escape(s.us)+' · 年度档案',s.usSeries)+'</div>'+
       '<p>低谷月份 '+Object.entries(w.lows).map(([d,v])=>d+' '+fmt(v)).join(' · ')+'。低于 P20 最长 '+w.duration+' 个月。</p>'+
       '<details><summary>历史分位、年度样本、拟合系数与留出绝对误差</summary><pre>'+escape(JSON.stringify({windows:b.windows,groups:b.groups,parameters:b.coef,validation:b.errors,states:s.states,annualUS:s.usSeries,annualCN:b.history},null,2))+'</pre></details>'
     }catch{el.textContent='行业数据加载失败，请检查 calibration.json';request=null}
   })
   return
 }
 if(!by('position-data'))return
 const data=JSON.parse(by('position-data').textContent),single=!!by('entry')
 const val=id=>by(id)?.value||''
 const link=r=>single?'#value':'stocks/'+r.symbol.replace(':','-')+'/'
 const title=r=>escape(r.name+' · '+r.sector+'　当前 '+fmt(r.current,4)+'　分位 '+pct(r.rank)+'　偏差 '+pct(r.premium)+'　OP2 '+fmt(r.score))
 if(single){
   by('company-fit').className='fit-grid'
   by('company-fit').innerHTML=fits(data[0].series)
   by('discount').oninput=()=>{const p=data[0].prices.fair;by('entry').textContent=ok(p)&&by('discount').checkValidity()?fmt(p*(1-Number(val('discount'))/100)):'—'}
   by('discount').oninput()
 }else for(const s of [...new Set(data.map(r=>r.sector))].sort())by('sector-filter').add(new Option(s,s))
 function range(r){
   const w=r.w,q=w.q
   const marks=[['●',r.current,'当前'],['◇',val('basis')==='normal'?r.manual:null,'人工'],...['fair','defensive','stress'].map((k,i)=>[['◆','▲','▼'][i],r.price>0&&r.current>0&&ok(r.prices[k])?r.current*r.prices[k]/r.price:null,['合理','防御','压力'][i]])]
   const top=Math.max(1,q[95]||0,...marks.map(m=>m[1]||0))
   const scale=v=>8+484*Math.log1p(v)/Math.log1p(top)
   const nums=Object.entries(q).map(([k,v])=>'P'+k+' '+fmt(v,4)).join('　')+'　'+marks.map(([m,v,t])=>t+' '+fmt(v,4)).join('　')
   const bands=w.n?[[5,95,8,'#bdcedb'],[10,90,14,'#82b3ba'],[25,75,20,'#27857d']].map(([l,h,a,c])=>'<rect x="'+scale(q[l])+'" y="'+(26-a/2)+'" width="'+Math.max(1,scale(q[h])-scale(q[l]))+'" height="'+a+'" fill="'+c+'"/>').join('')+'<path d="M'+scale(q[50])+' 13v26" stroke="#112e47" stroke-width="2"/>':''
   return '<a class="range-row" href="'+link(r)+'" title="'+title(r)+'　'+nums+'"><span>'+escape(r.name)+'<small>'+r.symbol+'</small></span><svg viewBox="0 0 500 53">'+bands+marks.map(([m,v],i)=>v>0?'<text x="'+scale(v)+'" y="'+[31,14,48,14,48][i]+'" text-anchor="middle" fill="'+['#a33624','#92661d','#1451a1','#00725a','#a33624'][i]+'">'+m+'</text>':'').join('')+'</svg><span>'+fmt(r.current)+' · '+pct(r.rank)+'<small>'+w.n+'/'+w.observed+' 月 '+pct(w.coverage)+'　'+(w.first?.slice(0,7)||'无有效样本')+'</small></span></a>'
 }
 function draw(){
   const rows=data.map(r=>{
     const p=r.positions[val('basis')],w=p.windows[val('horizon')]
     return {...r,w,current:p.current,rank:w.rank,premium:r.premiums[val('benchmark')||'fair']}
   }).filter(r=>(!val('sector-filter')||r.sector===val('sector-filter'))&&(r.name+r.symbol).toLowerCase().includes(val('find-stock').trim().toLowerCase())&&
     (!val('max-rank')||ok(r.rank)&&r.rank*100<=+val('max-rank'))&&(!val('max-premium')||ok(r.premium)&&r.premium*100<=+val('max-premium'))&&(!val('min-score')||ok(r.score)&&r.score>=+val('min-score')))
   const key=val('position-order')||'rank'
   rows.sort((a,b)=>!ok(a[key])?Number(ok(b[key])):!ok(b[key])?-1:(a[key]-b[key])*(key==='score'?-1:1))
   by('ranges').innerHTML='<small>'+rows.length+' 家 · 每行独立 log(1 + 倍数) 坐标 · 当前值 / 分位</small>'+rows.map(range).join('')
   if(single)return
   const included=new Set(rows.map(r=>r.symbol))
   document.querySelectorAll('.overview tbody tr').forEach(tr=>tr.dataset.positionExcluded=included.has(tr.dataset.symbol)?'0':'1')
   filter()
   const pts=rows.filter(r=>ok(r.rank)&&ok(r.premium)),size=val('bubble'),max=Math.max(1,...pts.map(r=>r[size]||0))
   const lo=Math.min(-.1,...pts.map(r=>r.premium)),hi=Math.max(.1,...pts.map(r=>r.premium)),y=v=>28+280*(hi-v)/(hi-lo)
   by('scatter').innerHTML='<small>相对'+(val('benchmark')==='fair'?'合理':'防御')+'价值偏差 · 绿色低于基准 · '+pts.length+' / '+rows.length+' 家可定位</small><svg viewBox="0 0 860 362">'+[hi,0,lo].map(v=>'<text x="2" y="'+y(v)+'">'+pct(v)+'</text><path stroke="#b4c7d3" d="M90 '+y(v)+'H837"/>').join('')+[0,25,50,75,100].map(x=>'<text text-anchor="middle" x="'+(95+x*7.2)+'" y="345">'+x+'%</text>').join('')+pts.map(r=>'<a href="'+link(r)+'"><circle cx="'+(95+r.rank*7.2)+'" cy="'+y(r.premium)+'" r="'+(4+11*Math.sqrt((r[size]||0)/max))+'" fill="'+(r.premium>0?'#cb6a41':'#007968')+'" fill-opacity=".72" stroke="white"><title>'+title(r)+'</title></circle></a>').join('')+'</svg>'
 }
 document.querySelectorAll('.position-controls input,.position-controls select').forEach(el=>el.oninput=draw)
 draw()
})()
