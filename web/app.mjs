import {el, rub, dates, city, flight, detailView, deals} from './details.mjs'

const labels={
  region:{ru:'Россия',near:'Ближнее зарубежье',resort:'Курорты',asia:'Азия',other:'Другие'},
  priority:{main:'Массовые',tourist:'Туристические',rare:'Редкие',other:'Без приоритета'}
}
const category=(r,key)=>Object.hasOwn(labels[key],r[key]) ? r[key] : 'other'

function compareOffers(a,b,order){
  if(!a || !b) return Number(!a)-Number(!b)
  const date=a.departure.localeCompare(b.departure)
  const price=a.priceKop-b.priceKop
  return order==='date' ? date||price : price||date
}

export function filterRoutes(routes, {origin, withinBudget, directOnly, region=[], priority=[], sort, order='name', start, end}) {
  const groups=sort && sort!=='none' ? Object.keys(labels[sort]) : null
  return routes.filter(r => !origin || r.origin === origin)
    .filter(r => (!region.length || region.includes(category(r,'region'))) &&
                 (!priority.length || priority.includes(category(r,'priority'))))
    .map(r => ({
    ...r, offers:r.offers.filter(o =>
      (!start || o.departure >= start) && (!end || o.departure <= end) &&
      (!directOnly || (o.stops === 0 && (r.tripType === 'one_way' || o.returnStops === 0))) &&
      (!withinBudget || (r.status === 'ok' && r.budgetKop != null && o.priceKop <= r.budgetKop)))
  })).filter(r => r.offers.length || (!directOnly && !withinBudget && !start && !end))
    .map(r=>{
      if(order!=='name') r.featured=r.offers.reduce((best,o)=>compareOffers(o,best,order)<0?o:best,undefined)
      return r
    })
    .sort((a,b)=>{
      if(!sort && order==='name') return 0
      const group=groups ? groups.indexOf(category(a,sort))-groups.indexOf(category(b,sort)) : 0
      return group || compareOffers(a.featured,b.featured,order) ||
        a.name.localeCompare(b.name,'ru')
    })
}

export const isStale = (stamp, now=Date.now()) => now-Date.parse(stamp) >= 3*3600000
const status = {partial:'Неполная выдача',error:'Данные не получены',empty:'Нет предложений в выдаче'}
const time = new Intl.DateTimeFormat('ru-RU',{timeZone:'Asia/Novosibirsk',dateStyle:'medium',timeStyle:'short'})

function routeLink(r) {
  const best = r.featured || r.offers[0]
  const link = el('a','','route')
  link.href = '#route/'+r.id+(best?.id && best!==r.offers[0] ? '/'+best.id : '')
  const head = el('div','','line')
  const title = el('strong',city(r.origin))
  head.append(title)
  link.append(head)
  if (status[r.status]) title.append(el('small',status[r.status],'over'))
  if (!best) return link
  title.append(el('small',dates(best)),el('small',flight(best)))
  const price = el('div',rub(best.priceKop),'money')
  if (r.budgetKop != null) {
    const diff = r.budgetKop-best.priceKop
    price.append(el('small',diff ? (diff>0?'В запасе ':'Выше на ')+rub(Math.abs(diff)):'Ровно в бюджете',
      diff>=0?'good':'over'))
  }
  head.append(price)
  const early = r.offers.find(o=>o.earlier)
  if (early && early!==best && early.departure<best.departure)
    link.append(el('div','Можно раньше · '+dates(early)+' · '+rub(early.priceKop),'early'))
  return link
}

function start() {
  const $ = sel=>document.querySelector(sel)
  const main=$('main'), form=$('form'), notice=$('#notice')
  let data, failed=false, loading=false
  const params=new URLSearchParams(location.search)
  let origin=params.get('from')||''
  $('#budget').checked=params.has('budget')
  $('#direct').checked=params.has('direct')
  const start=$('#start'), end=$('#end')
  start.value=params.get('start')||''
  end.value=params.get('end')||''
  $('#clearDates').onclick=()=>{start.value=end.value=''; update()}
  const reset=el('button','Сбросить фильтры')
  const sort=$('#sort')
  const order=$('#order')
  if(['priority','none'].includes(params.get('sort'))) sort.value=params.get('sort')
  if(['price','date'].includes(params.get('order'))) order.value=params.get('order')
  const controls=[]
  for(const [key,options] of Object.entries(labels)){
    const row=el('div','','choices')
    row.setAttribute('role','group')
    const title=key==='region'?'Направления':'Приоритет'
    row.setAttribute('aria-label',title)
    row.append(el('strong',title))
    for(const [value,name] of Object.entries(options)){
      const label=el('label'), box=el('input')
      box.type='checkbox'
      box.name=key
      box.value=value
      box.checked=params.getAll(key).includes(value)
      controls.push(box)
      label.append(box,name)
      row.append(label)
    }
    $('#categories').append(row)
  }
  reset.onclick=()=>form.reset()
  form.onreset=()=>{origin=''; queueMicrotask(update)}
  function update() {
    const query=new URLSearchParams()
    if(start.value) query.set('start',start.value)
    if(end.value) query.set('end',end.value)
    for(const box of controls) if(box.checked) query.append(box.name,box.value)
    if(sort.value!=='region') query.set('sort',sort.value)
    if(order.value!=='name') query.set('order',order.value)
    if(origin) query.set('from',origin)
    if($('#budget').checked) query.set('budget','1')
    if($('#direct').checked) query.set('direct','1')
    history.replaceState(null,'',location.pathname+'?'+query+location.hash)
    render()
  }
  for(const button of form.querySelectorAll('nav button')){
    button.type='button'
    button.onclick=()=>{origin=button.value; update()}
  }
  form.onchange=update
  function freshness(){
    notice.replaceChildren()
    if(failed || (data && isStale(data.generatedAt))){
      const retry=el('button','Обновить')
      retry.onclick=load
      notice.append(failed?'Не удалось обновить цены. ':'Сбор был более трёх часов назад. Цены могли измениться. ',retry)
    }
  }
  function render(){
    freshness()
    if(!data) return
    $('#stamp').textContent='Сбор '+time.format(new Date(data.generatedAt))+' · НСК'
    main.replaceChildren()
    const directOnly=$('#direct').checked
    for(const box of controls){
      box.parentElement.hidden=!data.routes.some(r=>category(r,box.name)===box.value)
      if(box.parentElement.hidden) box.checked=false
    }
    const selected=new FormData(form)
    const keyName=sort.value
    const invalid=start.value && end.value && start.value>end.value
    $('#dateError').textContent=invalid?'Конечная дата должна быть не раньше начальной.':''
    $('#clearDates').hidden=!start.value && !end.value
    const routes=filterRoutes(data.routes,{origin,sort:keyName,order:order.value,start:start.value,end:end.value,
      region:selected.getAll('region'), priority:selected.getAll('priority'),withinBudget:$('#budget').checked,directOnly})
    const detail=location.hash.startsWith('#route/')
    form.hidden=detail
    for(const b of form.querySelectorAll('nav button')) b.setAttribute('aria-pressed',String(origin===b.value))
    if(detail){
      const back=el('a','← Все направления','wide back')
      back.href='#'
      main.append(back)
      const route=routes.find(r=>r.id===location.hash.slice(7).split('/')[0])
      if(route?.offers.length) detailView(main,start.value||end.value ? {...route,previous:null} : route,data.generatedAt)
      else main.append(el('p','Вариант недоступен. Проверьте фильтры и дату последнего сбора.'))
      return
    }
    if(routes.length) main.append(deals(routes))
    $('#count').textContent='Направлений: '+new Set(routes.map(r=>r.destination)).size
    if(invalid) return
    let current
    const groups=new Map()
    for(const r of routes){
      const group=keyName==='none' ? undefined : category(r,keyName)
      if(group!==current){
        current=group
        main.append(el('h2',labels[keyName][group],'wide group-title'))
      }
      const key=[group,r.destination,r.tripType,r.budgetKop].join('/')
      if(!groups.has(key)){
        const article=el('article'), head=el('div','','line'), title=el('h3',r.name)
        title.append(el('small',r.tripType==='round_trip'?'Туда и обратно':'В одну сторону'))
        head.append(title,el('small',r.budgetKop?'до '+rub(r.budgetKop):'Без лимита'))
        article.append(head)
        main.append(article)
        groups.set(key,article)
      }
      groups.get(key).append(routeLink(r))
    }
    if(!routes.length) main.append(el('p',data.routes.length?'Нет подходящих вариантов':'Нет активных направлений'),reset)
  }
  async function load(){
    if(loading) return
    loading=true
    try {
      const response=await fetch('./data.json',{cache:'no-store'})
      if(!response.ok) throw Error()
      const next=await response.json()
      if(next.schemaVersion!==1 || !Array.isArray(next.routes) || !Number.isFinite(Date.parse(next.generatedAt))) throw Error()
      data=next
      failed=false
    } catch {
      failed=true
      if(!data) $('#stamp').textContent='Нет данных'
    } finally { loading=false }
    render()
  }
  window.addEventListener('hashchange',()=>{render();window.scrollTo(0,0)})
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)load()})
  setInterval(freshness,60000)
  load()
}
if(typeof document!=='undefined') start()
