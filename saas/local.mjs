import http from 'node:http'
import {readFile} from 'node:fs/promises'
import handler from './api/handler.js'
const port=Number(process.env.PORT||4173);
process.env.ORIGIN??='http://127.0.0.1:'+port;
process.env.NANOU_SQLITE??='./local.sqlite';
const types={svg:'image/svg+xml',png:'image/png',css:'text/css',js:'application/javascript',webmanifest:'application/manifest+json',html:'text/html',ico:'image/x-icon'}
http.createServer(async(req,res)=>{
 if(req.url.startsWith('/api/'))return handler(req,res)
 let path=req.url.split('?')[0]
 if(!/^\/(?:icons\/)?[a-z0-9-]+\.(?:html|js|css|png|svg|webmanifest|ico)$/.test(path))path='/index.html'
 try{const data=await readFile('public'+path);res.writeHead(200,{'content-type':types[path.split('.').pop()],'X-Content-Type-Options':'nosniff',"Content-Security-Policy":"default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",'Referrer-Policy': 'no-referrer'});res.end(data)}catch{res.writeHead(404);res.end()}
}).listen(port,process.env.HOST||'127.0.0.1')
