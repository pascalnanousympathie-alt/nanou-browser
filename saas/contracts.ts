export type Role='user'|'support'|'admin'|'owner'
export type Plan={name:string;price:number;quota:number;slots:number}
export type Ledger={id:string;at:number;state:'pending'|'ok'|'failed'|'expired';month:string;cost:number;op:string;ms?:number;bytes?:number}
export type Account={id:string;name:string;role:Role;plan:number;used:number;bonus:number;events:Ledger[]}
export function projectedDays(a:Account,p:Plan,daysElapsed:number):number|null{
 return a.used>0?Math.max(0,Math.floor((p.quota+a.bonus-a.used)*daysElapsed/a.used)):null
}
