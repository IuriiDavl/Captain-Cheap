import test from 'node:test'
import assert from 'node:assert/strict'
import {filterRoutes, isStale} from '../../web/app.mjs'

test('departure bounds include endpoints and combine with price and stops', () => {
  const offers=['2026-12-31','2027-01-01','2027-01-02'].map((departure,i)=>({
    departure,priceKop:10+i,stops:i===0?1:0,returnDate:'2027-01-14',returnStops:0
  }))
  const routes=[{offers,status:'ok',budgetKop:11,tripType:'round_trip'},{offers:[]}]
  const start=offers[0].departure, end=offers[1].departure
  assert.deepEqual(filterRoutes(routes,{start,end})[0].offers,offers.slice(0,2))
  assert.deepEqual(filterRoutes(routes,{start:end})[0].offers,offers.slice(1))
  assert.deepEqual(filterRoutes(routes,{end:start})[0].offers,[offers[0]])
  assert.deepEqual(filterRoutes(routes,{start:end,end})[0].offers,[offers[1]])
  assert.deepEqual(filterRoutes(routes,{start,directOnly:true,withinBudget:true})[0].offers,[offers[1]])
  assert.equal(filterRoutes(routes,{start:end,end:start}).length,0)
  assert.equal(filterRoutes(routes,{start}).length,1)
  assert.equal(filterRoutes(routes,{}).length,2)
})

test('test_filter_direct', () => {
  const routes = [{tripType:'round_trip', origin:'OVB', budgetKop:2500000, status:'ok',
    offers:[{priceKop:2000000,stops:0,returnStops:1},{priceKop:2600000,stops:0,returnStops:0}]},
    {origin:'BAX', status:'error', offers:[]}]
  assert.equal(filterRoutes(routes, {}).length, 2)
  assert.equal(filterRoutes(routes, {directOnly:true})[0].offers[0].priceKop,2600000)
  assert.equal(filterRoutes(routes, {directOnly:true,withinBudget:true}).length,0)
  assert.equal(filterRoutes(routes, {origin:'BAX'})[0].status,'error')
  assert.ok(isStale('2026-12-01T10:00:00Z', Date.parse('2026-12-01T13:00:00Z')))
})

test('combine groups, priorities and origins without changing source order', () => {
  const routes = [['asia','rare','OVB'],['ru','main','OVB'],['near','main','OVB'],['ru','main','BAX']]
    .map(([region,priority,origin],id)=>({id,region,priority,origin,name:String(id),offers:[]}))
  const ids = options=>filterRoutes(routes,options).map(r=>r.id)
  assert.deepEqual(ids({origin:'OVB', region:['ru','asia'], priority:['main']}),[1])
  assert.deepEqual(ids({sort:'priority'}),[1,2,3,0])
  assert.deepEqual(ids({sort:'region'}),[1,3,2,0])
  assert.deepEqual(ids({}),[0,1,2,3])
})
