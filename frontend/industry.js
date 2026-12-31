(() => {
 const el=id=>document.getElementById(id)
 const {models,parameters,rate,old}=JSON.parse(el('study-input').textContent)
 const fmt=(v,p=false)=>v==null?'未知':p?(v*100).toFixed(2)+'%':v.toFixed(2)
 function update(){
   const name=el('anchor').value,m=models[name]
   const series=a=>a.map(v=>fmt(v)).join(' / ')||'无法计算'
   el('cost').textContent='初始 PE '+series(parameters[name].slice(0,3))+'　调整 PE '+series(m.pe)+'　基本面 PE '+fmt(m.justified)+'　Ke '+fmt(m.ke,true)+'（'+(rate?'国债 '+rate+' 与假设贝塔':'行业假设')+'）　WACC '+(m.wacc==null?'不适用':fmt(m.wacc,true))+'（'+m.source+'）'
   for(const row of el('research-methods').tBodies[0].rows){
     const key=row.cells[0].textContent,c=m.cases[key]
     row.hidden=!!el('method').value&&key!==el('method').value
     const values=[...c.values,c.mos,c.delta]
     values.forEach((v,i)=>{
       const cell=row.cells[i+1]
       cell.dataset.raw=v??''
       cell.textContent=v==null&&i<3&&i!==1&&key!=='行业调整 PE'?'不适用':fmt(v,i===3)
     })
     row.cells[6].textContent=c.reason?c.reason+(old==null?'，原模型也无结果':'，沿用原模型 '+fmt(old)):'可计算'
   }
   el('research-methods').dispatchEvent(new Event('resort'))
 }
 el('anchor').onchange=el('method').onchange=update
 update()
})()
