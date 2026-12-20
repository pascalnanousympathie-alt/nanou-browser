import {readFileSync,writeFileSync} from 'node:fs'
import ts from 'typescript'
const get=p=>readFileSync(p,'utf8')
const util=ts.transpile(get('contracts.ts'),{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}).replace('export function','function')
const script=get('public/app.js').replace(/^import .*projectedDays.*\n/,'')
writeFileSync('public/forecast.js',util.replace('function projectedDays','export function projectedDays'))
const logo='data:image/svg+xml;base64,'+readFileSync('public/icons/mark.svg').toString('base64')
const html=get('public/index.html').replace(/<link .*?<\/script>/,'<style>'+get('public/style.css')+'</style>').replace('</body>',()=>'<script>window.NANOU_OFFLINE=true;window.NANOU_MARK="'+logo+'";\n'+util+'\n'+script.replaceAll('/icons/mark.svg',logo)+'<\/script></body>')
writeFileSync('Nanou-Preview.html',html)
