import {readFileSync} from 'node:fs';
export async function storage(url,filename){
 let run;
 if(url){
  const {Pool}=await import('pg'), pool=new Pool({connectionString:url,max:3});
  run=async(sql,args)=>{let n=0;const r=await pool.query(sql.replaceAll('?',()=>'$'+(++n)),args);return {rows:r.rows,meta:{changes:r.rowCount}}};
 }else{
  if(process.env.VERCEL||process.env.NETLIFY)throw Error('Persistent database required');
  const {DatabaseSync}=await import('node:sqlite'),db=new DatabaseSync(filename||':memory:');
  db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
  run=async(sql,args)=>{const q=db.prepare(sql);if(/^SELECT/i.test(sql))return {rows:q.all(...args)};return {meta:q.run(...args)}}
 }
 return {prepare(sql){return {bind(...args){return {run:()=>run(sql,args),first:async()=> (await run(sql,args)).rows[0],all:async()=> (await run(sql,args)).rows}}}}}
}
