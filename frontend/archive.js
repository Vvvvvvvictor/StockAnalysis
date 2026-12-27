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
