#!/usr/bin/env bash
set -eu
[[ "${1:-}" =~ ^https://[a-f0-9]{24}--nanou-browser-ai-preview\.netlify\.app$ ]] || exit 2
dir=$(mktemp -d)
for p in / /login /dashboard /admin /usage /payments /documentation /api/health /api/me /api/admin /api/google /app.js /style.css /forecast.js /manifest.webmanifest /favicon.ico /icons/mark.svg /icons/192.png /icons/512.png; do
 curl --max-time 45 --silent --show-error --proto '=https' -w "$p %{http_code} %{content_type} %{size_download} %{time_total}\\n" -o "$dir/r${p//\//_}" "$1$p" &
done;wait
node --input-type=module - "$dir" <<'JS'
import {readFileSync} from 'node:fs'
const read=p=>readFileSync(process.argv[2]+'/r_'+p)
const health=JSON.parse(read('api_health'))
console.log('Integrations',Object.fromEntries(['db','google','mcp','paypal','stripe'].map(k=>[k,!!health[k]])))
for(const p of ['app.js','style.css','forecast.js','manifest.webmanifest','favicon.ico','icons/mark.svg','icons/192.png','icons/512.png']){
 console.log(p,read(p.replaceAll('/','_')).equals(readFileSync('public/'+p))?'identical':'different')
}
JS
