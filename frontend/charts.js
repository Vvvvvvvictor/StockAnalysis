// Shared across financial series, score bars, scenarios and the screening scatter.
const tip=document.createElement('div')
tip.id='chart-tip'
tip.role='tooltip'
tip.hidden=true
document.body.append(tip)
function hideTip(){tip.hidden=true}
function pointTip(e){
 const p=e.target.closest('[data-tip]')
 if(!p){hideTip();return}
 tip.textContent=p.dataset.tip+(p.dataset.money?'\n'+chartNumber(+p.dataset.money,'元'):'')
 tip.hidden=false
 const r=p.getBoundingClientRect(), x=e.clientX||r.left+r.width/2, y=e.clientY||r.top
 const w=tip.offsetWidth,h=tip.offsetHeight
 tip.style.left=Math.max(6,Math.min(innerWidth-w-6,x+14+w<innerWidth?x+14:x-w-14))+'px'
 tip.style.top=Math.max(6,Math.min(innerHeight-h-6,y>h+15?y-h-12:y+16))+'px'
}
for(const name of ['pointerover','pointermove','pointerdown','focusin','click'])document.addEventListener(name,pointTip,true)
document.addEventListener('pointerout',e=>{if(e.pointerType==='mouse')hideTip()})
document.addEventListener('keydown',e=>{if(e.key==='Escape')hideTip()})
addEventListener('scroll',()=>{if(!document.querySelector('[data-tip]:hover'))hideTip()},true)
addEventListener('resize',hideTip)
const amountScale=v=>Math.abs(v)>=1e8?[1e8,'亿元']:Math.abs(v)>=1e4?[1e4,'万元']:[1,'元']
const chartNumber=(v,unit)=>{
 const [scale,suffix]=unit==='元'?amountScale(v):[unit==='比率'?.01:1,unit==='比率'?'%':unit]
 return (v/scale).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})+suffix
}
function plot(el,rows,keys,{names,unit,basis,line=false,select}){
 const vals=rows.flatMap(r=>keys.map(k=>r[k])).filter(Number.isFinite)
 if(!vals.length){el.textContent='缺少可绘制的数据，请查看数据健康。';return}
 const lo=Math.min(0,...vals),hi=Math.max(0,...vals),span=hi-lo||1
 const [scale,suffix]=unit==='元'?amountScale(Math.max(-lo,hi)):[unit==='比率'?.01:1,unit==='比率'?'%':unit]
 const power=10**Math.floor(Math.log10(span/4))
 const step=[1,2,2.5,5,10].find(v=>v*power>=span/4)*power
 const bottom=Math.floor(lo/step),top=Math.ceil(hi/step)||(!lo?1:0)
 const w=Math.max(245,el.clientWidth), left=68, right=w-34
 const dx=(right-left)/rows.length,x=i=>left+dx*(i+.5),y=v=>197-160*(v/step-bottom)/(top-bottom)
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
 function add(tag,attrs,text,parent=svg){
   const n=document.createElementNS(svg.namespaceURI,tag)
   for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v)
   if(text!=null)n.textContent=text
   parent.append(n)
   return n
 }
 svg.setAttribute('viewBox','0 0 '+w+' 238')
 svg.setAttribute('aria-label',Object.values(names).join('、')+' · '+basis)
 svg.classList.add('series')
 add('text',{x:4,y:17},suffix+' · '+basis)
 for(let i=bottom;i<=top;i++){
   const yy=y(i*step)
   add('path',{d:'M'+left+' '+yy+' H'+right,stroke:i?'var(--edge)':'var(--muted)'})
   add('text',{x:left-6,y:yy+4,'text-anchor':'end'},Number((i*step/scale).toPrecision(5)))
 }
 const period=r=>r.period||r.date
 const byPeriod=new Map(rows.map(r=>[period(r),r]))
 const stride=Math.max(1,Math.ceil(76/dx))
 rows.forEach((r,i)=>{
   if((rows.length-i-1)%stride)return
   const d=period(r),label=basis==='年度'?d.slice(0,4):r.label||d.slice(0,10)
   add('text',{x:x(i),y:220,'text-anchor':'middle'},label)
 })
 keys.forEach((k,n)=>{
   const color=['var(--a)','var(--gold)','#8a98ff','#e18290'][n]
   let prev
   rows.forEach((r,i)=>{
     const v=r[k]
     if(!Number.isFinite(v)){prev=null;return}
     const a=x(i),b=y(v),d=period(r),width=dx*.72
     const prior=byPeriod.get((Number(d.slice(0,4))-1)+d.slice(4))?.[k]
     const change=Number.isFinite(prior)&&prior!==0&&!basis.includes('快照')?'\n同比 '+chartNumber((v-prior)/Math.abs(prior),'比率'):''
     const label=names[k]+' · '+chartNumber(v,unit)+(unit==='元'&&Math.abs(v)>=1e4?'（'+v.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})+'元）':'')+'\n'+d+' · '+basis+(r.note?'\n'+r.note:'')+change
     const attrs={fill:color,'data-tip':label,'aria-label':label,tabindex:0}
     let shape
     if(line||keys.length>1){
       if(prev)add('path',{d:'M'+prev+' L'+a+' '+b,stroke:color,'stroke-width':2,'pointer-events':'none'})
       shape=add('circle',{...attrs,cx:a,cy:b,r:3})
       prev=a+' '+b
     }else shape=add('rect',{...attrs,x:a-width/2,y:Math.min(b,y(0)),width,height:Math.max(1,Math.abs(b-y(0))),rx:1})
     add('title',{},label,shape)
     if(select){
       shape.onclick=()=>select(r)
       shape.onkeydown=e=>{if(e.key==='Enter')select(r)}
     }
   })
 })
 el.replaceChildren(svg)
}
