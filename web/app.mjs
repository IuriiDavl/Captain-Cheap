import {el, rub, dates, city, flight, detailView, deals} from './details.mjs'

export function filterRoutes(routes, {origin, withinBudget, directOnly}) {
  return routes.filter(r => !origin || r.origin === origin).map(r => ({
    ...r, offers:r.offers.filter(o =>
      (!directOnly || (o.stops === 0 && (r.tripType === 'one_way' || o.returnStops === 0))) &&
      (!withinBudget || (r.status === 'ok' && r.budgetKop != null && o.priceKop <= r.budgetKop)))
  })).filter(r => r.offers.length || (!directOnly && !withinBudget))
}

export const isStale = (stamp, now=Date.now()) => now-Date.parse(stamp) >= 3*3600000
const status = {partial:'Неполная выдача',error:'Данные не получены',empty:'Нет предложений в выдаче'}
const time = new Intl.DateTimeFormat('ru-RU',{timeZone:'Asia/Novosibirsk',dateStyle:'medium',timeStyle:'short'})

function routeLink(r) {
  const best = r.offers[0]
  const link = el('a','','route')
  link.href = '#route/'+r.id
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
  const reset=el('button','Сбросить фильтры')
  reset.onclick=()=>{origin=''; $('#budget').checked=$('#direct').checked=false; update()}
  function update() {
    const query=new URLSearchParams()
    if(origin) query.set('from',origin)
    if($('#budget').checked) query.set('budget','1')
    if($('#direct').checked) query.set('direct','1')
    history.replaceState(null,'',location.pathname+'?'+query+location.hash)
    render()
  }
  for(const button of form.querySelectorAll('button')){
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
    const routes=filterRoutes(data.routes,{origin,withinBudget:$('#budget').checked,directOnly})
    const detail=location.hash.startsWith('#route/')
    form.hidden=detail
    for(const b of form.querySelectorAll('button')) b.setAttribute('aria-pressed',String(origin===b.value))
    if(detail){
      const back=el('a','← Все направления','wide back')
      back.href='#'
      main.append(back)
      const route=routes.find(r=>r.id===location.hash.slice(7).split('/')[0])
      if(route?.offers.length) detailView(main,route,data.generatedAt)
      else main.append(el('p','Вариант недоступен. Проверьте фильтры и дату последнего сбора.'))
      return
    }
    if(routes.length) main.append(deals(routes))
    const groups=new Map()
    for(const r of routes){
      const key=[r.destination,r.tripType,r.budgetKop].join('/')
      if(!groups.has(key)){
        const article=el('article'), head=el('div','','line'), title=el('h2',r.name)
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
