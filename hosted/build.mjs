import {build} from 'esbuild'
import {readFileSync,readdirSync} from 'node:fs'
const files = {'/':readFileSync('client/index.html','utf8')}
for (const f of readdirSync('client/assets')) files['/assets/'+f]=readFileSync('client/assets/'+f,'utf8')
await build({entryPoints:['worker.js'],outfile:'dist/server/index.js',bundle:true,format:'esm',
 platform:'browser',target:'es2022',minify:true,define:{FRESH_FILES:JSON.stringify(files)}})
