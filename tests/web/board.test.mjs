import test from 'node:test'
import assert from 'node:assert/strict'
import {filterRoutes, isStale} from '../../web/app.mjs'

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
