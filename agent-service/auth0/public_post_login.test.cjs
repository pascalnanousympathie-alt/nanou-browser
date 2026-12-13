const {test}=require("node:test");
const assert=require("node:assert/strict");
const {onExecutePostLogin}=require("./public_post_login.cjs");
const origin="https://sandbox.example.org";
const fixture=()=>({
  secrets:{NANOU_PUBLIC_TENANT_ID:"sandbox-tenant",NANOU_PUBLIC_CLIENT_ID:"sandbox-client",
    NANOU_PUBLIC_RESOURCE:origin+"/mcp",NANOU_PUBLIC_GOOGLE_CONNECTION_ID:"con_fixture"},
  tenant:{id:"sandbox-tenant"},client:{client_id:"sandbox-client"},
  resource_server:{identifier:origin+"/mcp"},
  transaction:{protocol:"oidc-basic-profile",response_type:["code"]},
  connection:{id:"con_fixture",strategy:"google-oauth2",name:"google"},
  user:{user_id:"google-oauth2|fixture",email:"Fixture-Admin@Example.org",email_verified:true,
    identities:[{provider:"google-oauth2",user_id:"fixture",isSocial:true,connection:"google"}]}
});
async function claims(event){
  const result={};
  await onExecutePostLogin(event,{accessToken:{setCustomClaim:(key,value)=>{result[key]=value;}}});
  return result;
}
test("signed claims only for the exact isolated tenant/client/API and code grant",async()=>{
  assert.deepEqual(await claims(fixture()),{
    [origin+"/claims/user_access"]:true,
    [origin+"/claims/verified_google_email"]:{email:"fixture-admin@example.org",email_verified:true,connection:"google-oauth2"}});
  for(const mutate of [
    e=>{e.tenant.id="owner-tenant"}, e=>{e.client.client_id="other-client"},
    e=>{e.resource_server.identifier="https://other.example.org/mcp"},
    e=>{e.transaction.protocol="oauth2-refresh-token"},
    e=>{e.transaction.protocol="oauth2-password"},
    e=>{e.transaction.response_type=["token"]},
    e=>{e.user.user_id="machine@clients"},
    e=>{delete e.secrets.NANOU_PUBLIC_CLIENT_ID},
  ]){const e=fixture();mutate(e);assert.deepEqual(await claims(e),{});}
});
test("linked or mismatched identity, unverified email and metadata cannot grant exemption",async()=>{
  for(const mutate of [
    e=>{e.user.email_verified=false}, e=>{e.user.email="not an email"},
    e=>{delete e.user.email;e.user.user_metadata={email:"fixture-admin@example.org",email_verified:true}},
    e=>{e.connection.id="other"},e=>{e.connection.strategy="auth0"},
    e=>{e.user.user_id="auth0|fixture"},
    e=>{e.user.identities.push({provider:"auth0",user_id:"other"})},
    e=>{e.user.identities[0].user_id="other"},e=>{e.user.identities[0].connection="other"},
    e=>{e.user.identities[0].isSocial=false},
  ]){const e=fixture();mutate(e);assert.deepEqual(await claims(e),{[origin+"/claims/user_access"]:true});}
});
