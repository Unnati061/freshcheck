import worker from './dist/server/index.js'
import assert from 'node:assert/strict'
const run=(path,urls)=>worker.fetch(new Request('https://example.org'+path,urls?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls})}:{}))
assert.equal((await run('/')).status,200)
assert.deepEqual((await (await run('/api/demo')).json()).map(x=>x.status),['Active','Expired','Unverified','Active','Expired','Active'])
globalThis.fetch=async url=>{
 if(url.endsWith('/robots.txt')) return new Response('User-agent: *\nAllow: /')
 if(url.includes('greenhouse.io')) return Response.json({id:12,title:'Test',questions:[{}],absolute_url:'https://boards.greenhouse.io/example/jobs/12'})
 assert.equal(url,'https://unstop.com/jobs/test-111/amp')
 return new Response('<html><body><h1>Test</h1><span>Registration Closed</span></body></html>')
}
const response=await run('/api/validate',['https://127.0.0.1/test','https://unstop.com/jobs/test-111','https://boards.greenhouse.io/example/jobs/12','https://unstop.com.evil.org/jobs/test-111'])
assert.deepEqual((await response.json()).map(x=>x.status),['Unverified','Expired','Active','Unverified'])
console.log('Smoke tests passed')
