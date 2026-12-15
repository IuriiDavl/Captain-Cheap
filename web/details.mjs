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
  main.append(section)
}
