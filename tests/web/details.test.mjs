import test from 'node:test'
import assert from 'node:assert/strict'
import {calendarByDay, topTen, nearest, series} from '../../web/details.mjs'
test('test_sparse_history',()=>{
 const offers=Array.from({length:12},(_,i)=>({departure:'2027-01-'+String(i+1).padStart(2,'0'),priceKop:12-i}))
 assert.equal(calendarByDay(offers).size,12)
 assert.equal(topTen(offers).length,10)
 assert.equal(nearest(offers,'2027-01-01',7).priceKop,6)
 assert.equal(series([{day:'2027-01-01'},{day:'2027-01-03'}],'2027-01-03',7).length,2)
})
