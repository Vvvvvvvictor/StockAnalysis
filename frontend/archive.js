const byId=id=>document.getElementById(id)
document.body.classList.toggle('light',localStorage.theme==='light')
byId('theme').onclick=()=>{document.body.classList.toggle('light');localStorage.theme=document.body.className}
const records=Array.from(document.querySelectorAll('#documents section'))
for(const field of ['year','category']){
 const values=[...new Set(records.map(r=>r.dataset[field]))].sort()
 for(const value of field==='year'?values.reverse():values)byId(field).add(new Option(value,value))
}
let page=0
function show(){
 const [year,kind,start,end,search]=['year','category','from','to','query'].map(id=>byId(id).value.trim())
 const selected=records.filter(r=>(!year||year===r.dataset.year)&&(!kind||kind===r.dataset.category)&&(!start||start<=r.dataset.date)&&(!end||end>=r.dataset.date)&&r.querySelector('a').textContent.toLowerCase().includes(search.toLowerCase()))
 const visible=new Set(selected.slice(page*40,page*40+40))
 records.forEach(r=>r.hidden=!visible.has(r))
 byId('prev').disabled=page===0
 byId('next').disabled=(page+1)*40>=selected.length
 byId('count').textContent=selected.length+' 条 · 第 '+(selected.length?page+1:0)+' / '+Math.ceil(selected.length/40)+' 页'
}
byId('prev').onclick=()=>{page--;show()}
byId('next').onclick=()=>{page++;show()}
document.querySelector('.archive-filters').oninput=()=>{page=0;show()}
show()
const storageKey='archive:'+location.pathname
let [field,direction]=JSON.parse(localStorage.getItem(storageKey)||'["date",-1]')
function order(){
 const get=r=>field==='title'?r.querySelector('a').textContent:r.dataset[field]
 records.sort((a,b)=>{
   const x=get(a),y=get(b)
   return !x?Number(!!y):!y?-1:direction*x.localeCompare(y,'zh-CN',{numeric:true})
 })
 byId('documents').append(...records)
 for(const b of byId('archive-sort').children){
   b.textContent=b.textContent.replace(/[↑↓↕]/g,'')+(field===b.dataset.field?(direction===1?'↑':'↓'):'↕')
   b.onclick=()=>{
     direction=field===b.dataset.field?-direction:1
     field=b.dataset.field
     localStorage.setItem(storageKey,JSON.stringify([field,direction]))
     order()
   }
 }
 page=0;show()
}
order()
