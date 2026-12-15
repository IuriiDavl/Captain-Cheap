export function el(tag,text='',cls=''){
  const node=document.createElement(tag)
  node.textContent=text
  node.className=cls
  return node
}
export const city=code=>({OVB:'Новосибирск',BAX:'Барнаул'})[code]||code
export const rub=kop=>(kop/100).toLocaleString('ru-RU')+' ₽'
const day=d=>new Date(d+'T00:00:00Z').toLocaleDateString('ru-RU',{day:'numeric', month:'short',year:'numeric',timeZone:'UTC'})
export const dates=o=>day(o.departure)+(o.returnDate?' — '+day(o.returnDate):'')
const stops=n=>n==null?'пересадки неизвестны':n===0?'прямой':n===1?'1 пересадка':'пересадки: '+n
export const flight=o=>stops(o.stops)+(o.returnDate?' / '+stops(o.returnStops)+' · ночей: '+(Date.parse(o.returnDate)-Date.parse(o.departure))/86400000:'')

function fare(o){
  const line=el('div','','line fare')
  const info=el('div',dates(o))
  info.append(el('small',flight(o)),el('strong',rub(o.priceKop)))
  line.append(info)
  if(/^https:\/\/(www\.)?aviasales\.ru\//.test(o.bookingUrl)){
    const a=el('a','Проверить цену','action')
    a.href=o.bookingUrl
    a.target='_blank'
    a.rel='noopener noreferrer'
    line.append(a)
  }
  return line
}

export function detailView(main,r,stamp){
  const section=el('section','','wide')
  section.append(el('h2',city(r.origin)+' → '+r.name),
    el('p',(r.tripType==='one_way'?'В одну сторону':'Туда и обратно')+
      (r.budgetKop?' · до '+rub(r.budgetKop):' · без лимита')))
  if(r.status==='partial') section.append(el('p','Неполная выдача','over'))
  const best=r.offers[0]
  section.append(el('strong','Дешевле всего'),fare(best))
  const early=r.offers.find(o=>o.earlier)
  if(early && early!==best && early.departure<best.departure)
    section.append(el('h3','Можно раньше · +'+rub(early.priceKop-best.priceKop)),fare(early))
  const today=new Date(stamp).toLocaleDateString('sv-SE',{timeZone:'Asia/Novosibirsk'})
  const selected=r.offers.find(o=>o.id && o.id===location.hash.split('/')[2])
  if(selected && selected!==best && selected!==early) section.append(el('h3','Выбранное предложение'),fare(selected))
  const previous=r.previous
  if(previous && r.status==='ok' && !location.search.includes('direct=')){
    const diff=best.priceKop-previous.priceKop
    const changed=previous.departure!==best.departure || previous.returnDate!==best.returnDate
    section.append(el('small','Минимум с '+day(previous.day)+' · '+(diff>0?'+':'')+rub(diff)+(changed?' · даты изменились':'')))
  }
  main.append(section,chart(r.history||[],today),upcoming(r.offers,today),calendar(r.offers))
  const list=el('section','','wide')
  list.append(el('h2','По возрастанию цены · до 10 вариантов'))
  for(const o of topTen(r.offers)) list.append(fare(o))
  main.append(list)
}


const distance=(a,b)=>(Date.parse(a)-Date.parse(b))/86400000
const cheapest=items=>items.reduce((best,o)=>!best||o.priceKop<best.priceKop?o:best,null)
export const topTen=offers=>[...offers].sort((a,b)=>a.priceKop-b.priceKop).slice(0,10)
export const nearest=(offers,today,n)=>cheapest(offers.filter(o=>distance(o.departure,today)>=0 && distance(o.departure,today)<n))
export const series=(history,today,n)=>history.filter(o=>distance(today,o.day)>=0 && distance(today,o.day)<n)
export function calendarByDay(offers){
  const map=new Map()
  for(const o of offers){
    if(!map.has(o.departure)||map.get(o.departure).priceKop>o.priceKop) map.set(o.departure,o)
  }
  return map
}

function chart(history,today){
  const box=el('section'), content=el('div'), tabs=el('nav')
  box.append(el('h2','История минимумов'),el('small','По всему направлению с исходными условиями поиска'),tabs,content)
  function show(n){
    for(const b of tabs.children) b.setAttribute('aria-pressed',String(b.value===String(n)))
    const points=series(history,today,n)
    content.replaceChildren()
    if(!points.length){content.append(el('p','За этот период данных нет.'));return}
    const prices=points.map(o=>o.priceKop)
    const min=Math.min(...prices), max=Math.max(...prices)
    const avg=Math.round(prices.reduce((a,b)=>a+b,0)/prices.length)
    const plot=el('div','','plot'), note=el('small')
    content.append(el('p','Минимум '+rub(min)+' · среднее '+rub(avg)),plot,note)
    function inspect(o){
      note.textContent=day(o.day)+' · '+rub(o.priceKop)+' · дней с данными: '+prices.length
    }
    for(const o of points){
      const bar=el('button')
      bar.setAttribute('aria-label',day(o.day)+' · '+rub(o.priceKop))
      bar.style.left=(n-1-distance(today,o.day))*100/n+'%'
      bar.style.width=90/n+'%'
      bar.style.height=20+75*(o.priceKop-min)/(max-min||1)+'%'
      bar.onfocus=bar.onclick=bar.onmouseenter=()=>inspect(o)
      plot.append(bar)
    }
    inspect(points.at(-1))
  }
  for(const n of [7,30,90]){
    const b=el('button',n+' дней')
    b.value=n
    b.onclick=()=>show(n)
    tabs.append(b)
  }
  show(30)
  return box
}

function upcoming(offers,today){
  const box=el('section')
  box.append(el('h2','Ближайшие вылеты'))
  for(const n of [7,14,30,60]){
    const o=nearest(offers,today,n)
    const row=el('div','','line')
    row.append(el('span','В течение '+n+' дн.'),el('strong',o?rub(o.priceKop):'Нет данных'))
    if(o){
      const select=el('button',dates(o))
      select.onclick=()=>result.replaceChildren(fare(o))
      row.append(select)
    }
    box.append(row)
  }
  const result=el('div')
  box.append(result)
  return box
}

function calendar(offers){
  const box=el('section','','wide')
  box.append(el('h2','Календарь вылетов'),el('small','Выберите месяц или дату, чтобы проверить лучший вариант.'))
  const days=calendarByDay(offers)
  const months=[...new Set([...days.keys()].map(d=>d.slice(0,7)))].sort()
  const tabs=el('nav'), grid=el('div','','calendar'), result=el('div')
  function show(m,best){
    for(const tab of tabs.children) tab.setAttribute('aria-pressed',String(tab.value===m))
    grid.replaceChildren()
    for(const name of ['Пн','Вт','Ср','Чт','Пт','Сб','Вс']) grid.append(el('small',name))
    const [year,month]=m.split('-').map(Number)
    const first=(new Date(year,month-1,1).getDay()+6)%7
    for(let i=0;i<first;i++) grid.append(el('span'))
    for(let i=1;i<=new Date(year,month,0).getDate();i++){
      const o=days.get(m+'-'+String(i).padStart(2,'0'))
      const cell=el(o?'button':'span',i)
      if(o){
        cell.append(el('small',rub(o.priceKop)))
        cell.onclick=()=>result.replaceChildren(fare(o))
        if(o===best) cell.className='lowest'
      }
      grid.append(cell)
    }
    result.replaceChildren(fare(best))
  }
  for(const m of months){
    const best=cheapest(offers.filter(o=>o.departure.startsWith(m)))
    const label=new Date(m+'-01T00:00:00').toLocaleDateString('ru-RU',{month:'short',year:'numeric'})
    const tab=el('button',label+' · '+rub(best.priceKop))
    tab.value=m
    tab.onclick=()=>show(m,best)
    tabs.append(tab)
  }
  box.append(tabs,grid,result)
  tabs.firstChild.click()
  return box
}

export function deals(routes){
  const box=el('details','','wide deals')
  const items=routes.flatMap(r=>r.offers.filter(o=>o.discountPercent!=null).map(o=>({r,o})))
    .sort((a,b)=>b.o.discountPercent-a.o.discountPercent)
  box.append(el('summary','Лучшие предложения · '+items.length))
  if(!items.length) box.append(el('small','Пока нет подтверждённых скидок. Для сравнения нужно достаточно дней наблюдений.'))
  for(const {r,o} of items){
    const link=el('a',city(r.origin)+' → '+r.name+' · '+dates(o)+' · '+rub(o.priceKop)+' · −'+o.discountPercent.toFixed(1)+'%')
    link.href='#route/'+r.id+'/'+o.id
    box.append(link)
  }
  return box
}

