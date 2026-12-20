import {handle} from '../../api/handler.js'
export default async (req,ctx)=>{
 const env={...process.env,NETLIFY:'true',ORIGIN:process.env.ORIGIN}
 return handle(req,env)
}
export const config={path:'/api/*'}
