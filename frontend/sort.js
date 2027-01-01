(() => {
 const collator=new Intl.Collator('zh-CN',{numeric:true})
 function value(cell){
   const s=(cell.dataset.raw ?? cell.textContent).trim()
   if(!s || /^(—|--|None|null|NaN|undefined|暂无|待核|未知|未摘录|无记录$|无$|缺|数据缺失|未取得|不适用|无法计算|历史观察不足|有效样本不足|估值未通过|东财报表样本不足)/.test(s))return null
   const m=s.replaceAll(',','').match(/^([-+]?\d*\.?\d+(?:e[+-]?\d+)?)\s*(%|万|亿)?元?$/i)
   return m?Number(m[1])*({'%':.01,万:1e4,亿:1e8}[m[2]]??1):s
 }
 function setup(t){
   if(t.dataset.sortable || !t.rows.length)return
   const head=t.rows[0], cols=[...head.cells]
   if(!cols.length || !cols.every(h=>h.tagName==='TH') || head.querySelector('[colspan]'))return
   t.dataset.sortable='1'
   const labels=cols.map(h=>h.textContent.trim())
   const area=t.closest('[id]') || t.closest('article') || document.body
   const key='sort:'+location.pathname+':'+(t.dataset.key || area.id+':'+labels.join('|')+':'+[...area.querySelectorAll('table')].indexOf(t))
   const title=t.dataset.pick || (t.closest('#screen,#industries') ? labels.slice(0,2).join(' · ') : '')
   if(title){
     const panel=document.createElement('details'),summary=document.createElement('summary')
     summary.textContent=title+' · 显示列'
     panel.append(summary)
     const sidebar=document.querySelector('aside')
     if(sidebar)sidebar.append(panel)
     else t.parentElement.before(panel)
     cols.slice(1).forEach((h,j)=>{
       const label=document.createElement('label'),box=document.createElement('input')
       box.type='checkbox'
       const pref=key+':hide:'+labels[j+1]
       box.checked=localStorage.getItem(pref)!=='1'
       function show(){
         for(const r of t.rows)if(r.cells.length===cols.length)r.cells[j+1].hidden=!box.checked
       }
       box.onchange=()=>{show();localStorage.setItem(pref,box.checked?'0':'1')}
       if(!box.checked)show()
       label.append(box,' '+labels[j+1]+' ')
       panel.append(label)
     })
   }
   let current=-1, direction=1
   function apply(i,d,save){
     if(i<0 || !cols[i])return
     current=i;direction=d
     const rows=[...t.rows].slice(1).filter(r=>r.cells.length===cols.length&&r.parentNode.tagName!=='TFOOT')
     const data=rows.map(r=>[r,value(r.cells[cols[i].cellIndex])])
     data.sort(([,a],[,b])=>a==null?Number(b!=null):b==null?-1:d*(typeof a==='number'&&typeof b==='number'?a-b:collator.compare(a,b)))
     for(const [r] of data)r.parentNode.append(r)
     cols.forEach(h=>h.removeAttribute('aria-sort'))
     cols[i].setAttribute('aria-sort',d===1?'ascending':'descending')
     if(save)localStorage.setItem(key,JSON.stringify([labels[i],d]))
   }
   cols.forEach((h,i)=>{
     const b=document.createElement('button')
     b.type='button';b.className='column-sort'
     b.append(...h.childNodes);h.append(b)
     b.onclick=()=>apply(i,current===i?-direction:1,true)
   })
   t.addEventListener('resort',()=>apply(current,direction,false))
   t.addEventListener('rank',e=>apply(cols.findIndex(h=>h.dataset.field===e.detail),-1,true))
   let label,d
   try{[label,d]=JSON.parse(localStorage.getItem(key)||'[]')}catch{localStorage.removeItem(key)}
   apply(labels.includes(label)?labels.indexOf(label):Number(t.dataset.default),d||-1,false)
 }
 document.querySelectorAll('table').forEach(setup)
 new MutationObserver(changes=>{
   for(const {addedNodes} of changes)for(const n of addedNodes){
     if(n.nodeType!==1)continue
     if(n.matches('table'))setup(n)
     else if(n.matches('tr,thead,tbody,th')&&n.closest('table'))setup(n.closest('table'))
     else if(!n.matches('tr,td,th'))n.querySelectorAll('table').forEach(setup)
   }
 }).observe(document.body,{childList:true,subtree:true})
})()
