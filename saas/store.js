import {readFileSync} from 'node:fs'
import {check} from './engine.js'
export async function storage(url,filename){
 let run,transaction,close
 if(url){
  const {Pool}=await import('pg'),pool=new Pool({connectionString:url,max:4,connectionTimeoutMillis:6000})
  const query=async(conn,sql,args=[])=>{
   let n=0
   const r=await conn.query(sql.replaceAll('?',()=>'$'+(++n)),args)
   return {rows:r.rows,meta:{changes:r.rowCount}}
  }
  run=(...args)=>query(pool,...args)
  transaction=async statements=>{
   const conn=await pool.connect()
   try{
    await conn.query('BEGIN')
    for(const [sql,values] of statements){
     if(!(await query(conn,sql,values)).meta.changes){await conn.query('ROLLBACK');return false}
    }
    await conn.query('COMMIT');return true
   }catch(e){await conn.query('ROLLBACK');throw e}finally{conn.release()}
  }
  close=()=>pool.end()
 }else{
  if(process.env.VERCEL||process.env.NETLIFY)throw Error('Persistent database required')
  const {DatabaseSync}=await import('node:sqlite'),db=new DatabaseSync(filename||':memory:')
  db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'))
  run=async(sql,args)=>{const q=db.prepare(sql);if(/^SELECT/i.test(sql))return {rows:q.all(...args)};return {meta:q.run(...args)}}
  transaction=async statements=>{
   db.exec('BEGIN IMMEDIATE')
   try{
    for(const [sql,values] of statements){
     if(!db.prepare(sql).run(...values).changes){db.exec('ROLLBACK');return false}
    }
    db.exec('COMMIT');return true
   }catch(e){db.exec('ROLLBACK');throw e}
  }
  close=()=>db.close()
 }
 async function commit(id,old,a,rev){
  const queries=[['UPDATE accounts SET rev=rev+1,payload=? WHERE id=? AND rev=?',[JSON.stringify(a),id,rev]]]
  const before=new Map((old.events||[]).map(e=>[e.id,JSON.stringify(e)]))
  for(const e of a.events||[]){
   const payload=JSON.stringify(e)
   if(before.get(e.id)===payload)continue
   const sql='INSERT INTO movements(uid,operation,at_ms,payload) VALUES(?,?,?,?)'
   queries.push([before.has(e.id)?sql+' ON CONFLICT(uid,operation) DO UPDATE SET payload=excluded.payload':sql,[id,e.id,e.at,payload]])
  }
  try{return await transaction(queries)}catch(e){
   check(e.code!=='23505'&&e.errcode!==1555,'Duplicate operation',409);throw e
  }
 }
 return {close,commit,prepare(sql){return {bind(...args){return {run:()=>run(sql,args),first:async()=> (await run(sql,args)).rows[0],all:async()=> (await run(sql,args)).rows}}}}}
}
