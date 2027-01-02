(() => {
 const table=$('.overview table'), head=table.rows[0]
 const fields=[...head.cells], keys=fields.map(h=>h.dataset.field)
 const fixed=['name','symbol'], optional=keys.filter(k=>!fixed.includes(k))
 const storage='vrt:overview:1', checks=new Map()
 const group=(...names)=>fields.filter(h=>names.includes(h.dataset.group)).map(h=>h.dataset.field)
 const presets={
  默认总览:[...keys.slice(0,keys.indexOf('symbol')),'industry','market','roic','conversion'],
  经营质量:group('评分','经营价值','盈利能力'),
  估值分析:['industry','close','market',...group('估值')],
  现金流与财务安全:['safety','core_da',...group('现金流及负债')],
  成长能力:['growth','roic','incremental',...group('成长性')],
  全部指标:optional
 }
 let state={}
 try{state=JSON.parse(localStorage.getItem(storage))||{}}catch{}
 const views=new Map(state.views||[])
 let selected=state.selected||presets.默认总览,drag
 const choice=$('#preset')
 function options(){
   choice.replaceChildren()
   for(const name of [...Object.keys(presets),'自定义组合',...views.keys()])choice.add(new Option(name,name))
 }
 function persist(){
   localStorage.setItem(storage,JSON.stringify({selected,views:[...views],preset:choice.value}))
 }
 function move(key,to){
   if(to<0||to>=selected.length)return
   const order=selected.slice()
   order.splice(order.indexOf(key),1)
   order.splice(to,0,key)
   render(order)
 }
 function render(order,name='自定义组合'){
   selected=[...new Set(order.filter(k=>optional.includes(k)))]
   choice.value=name
   $('#delete-view').disabled=!views.has(name)
   const visible=[...fixed,...selected]
   const rest=optional.filter(k=>!selected.includes(k))
   for(const row of table.rows){
     const cells=new Map([...row.cells].map(c=>[c.dataset.field,c]))
     for(const key of [...visible,...rest]){
       const cell=cells.get(key)
       cell.hidden=!visible.includes(key)
       row.append(cell)
     }
   }
   $('#order').replaceChildren()
   checks.forEach((input,k)=>input.checked=visible.includes(k))
   selected.forEach((key,i)=>{
     const item=document.createElement('div')
     item.textContent='⠿ '+checks.get(key).parentElement.textContent
     item.dataset.key=key
     item.draggable=true
     item.ondragstart=e=>{drag=key;e.dataTransfer.setData('text/plain',key)}
     item.ondragover=e=>e.preventDefault()
     item.ondrop=e=>{e.preventDefault();if(drag)move(drag,i)}
     item.ondragend=()=>{drag=null}
     for(const delta of [-1,1]){
       const b=document.createElement('button')
       b.textContent=delta<0?'↑':'↓'
       b.onclick=()=>move(key,i+delta)
       item.append(b)
     }
     $('#order').append(item)
   })
   persist()
 }
 const groups=new Map()
 for(const h of fields){
   const {field:key,group:name}=h.dataset
   if(!groups.has(name)){
     const d=document.createElement('details'),s=document.createElement('summary')
     s.textContent=name;d.append(s);groups.set(name,d);$('#groups').append(d)
   }
   const label=document.createElement('label'),input=document.createElement('input')
   input.type='checkbox';input.value=key;input.disabled=fixed.includes(key)
   input.onchange=()=>render(input.checked?[...selected,key]:selected.filter(k=>k!==key))
   checks.set(key,input)
   label.append(input,h.textContent.trim())
   groups.get(name).append(label)
 }
 choice.onchange=()=>render(views.get(choice.value)||presets[choice.value]||selected,choice.value)
 $('#select-all').onclick=()=>render(optional,'全部指标')
 $('#clear-columns').onclick=()=>render([])
 $('#reset-columns').onclick=()=>render(presets.默认总览,'默认总览')
 $('#save-view').onclick=()=>{
   const input=$('#view-name'),s=input.value.trim()
   if(!s||Object.hasOwn(presets,s)||s==='自定义组合'){input.focus();return}
   views.set(s,selected.slice());input.value='';options();render(selected,s)
 }
 $('#delete-view').onclick=()=>{views.delete(choice.value);options();render(selected)}
 function csv(full){
   const cols=[...head.cells].filter(h=>full||!h.hidden)
   const quote=v=>'"'+v.replaceAll('"','""')+'"'
   const lines=[cols.map(h=>quote(h.textContent+(h.dataset.unit?' ('+(h.dataset.unit==='%'?'比例':h.dataset.unit)+')':''))).join(',')]
   for(const row of table.tBodies[0].rows){
     if(row.hidden)continue
     lines.push(cols.map(h=>{
       const c=row.cells[h.cellIndex]
       return quote(c.dataset.raw??c.textContent.trim())
     }).join(','))
   }
   const a=document.createElement('a')
   a.href=URL.createObjectURL(new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'}))
   a.download='研究总览.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 }
 $('#csv-view').onclick=()=>csv(false)
 $('#csv-all').onclick=()=>csv(true)
 options()
 render(selected,state.preset||'默认总览')
})()
