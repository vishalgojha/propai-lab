import { PGlite } from '@electric-sql/pglite';
import fs from 'fs';
// Local disposable Postgres (PGlite). Run: npm i @electric-sql/pglite, then
// node tests/submitted_post_sharing_pglite.mjs <migration files in order, 20261119090000..20261129210000>
const R=new URL('../',import.meta.url).pathname;
const db=new PGlite();
const ex=async(sql,label)=>{try{await db.exec(sql);console.log('ok',label)}catch(e){console.log('FAIL',label,e.message.slice(0,300));process.exit(1)}};
await ex(`create role anon; create role authenticated; create role service_role; create schema auth;
create table auth.users(id uuid primary key); create table organizations(id uuid primary key);
create table org_whatsapp_connections(id bigint primary key,organization_id uuid,broker_id text,is_active boolean,phone_number text);
create table organization_group_connections(id bigint primary key,organization_id uuid,whatsapp_connection_id bigint,group_jid text,group_name text,is_active boolean,opted_out boolean,public_market_source boolean,updated_at timestamptz);
create table raw_messages(id bigint primary key,tenant_id uuid,message text,timestamp timestamptz,sender_phone text,sender_jid text,is_group boolean,source text,pipeline_version text,raw_payload jsonb,event_id text,message_uid text,synced_at timestamptz);
create table external_agent_api_keys(id uuid primary key,tenant_id uuid,scopes text[],revoked_at timestamptz);
create table whatsapp_conversations(tenant_id uuid,broker_id text,conversation_type text,conversation_jid text,display_name text);
create table broker_whatsapp_devices(whatsapp_connection_key text,device_jid text);`,'stubs');
for (const f of process.argv.slice(2)) await ex(fs.readFileSync(R+'supabase/migrations/'+f,'utf8'),f);
const q=async(s,p)=>(await db.query(s,p)).rows;
const A='00000000-0000-0000-0000-00000000000a',B='00000000-0000-0000-0000-00000000000b',U='00000000-0000-0000-0000-0000000000f1';
await q(`insert into auth.users values($1)`,[U]); await q(`insert into organizations values($1),($2)`,[A,B]);
const ins=(id,t,src,grp,msg='Lodha 3 bhk for sale in Bandra, serious buyers only')=>q(`insert into raw_messages(id,tenant_id,message,timestamp,is_group,source,raw_payload,synced_at) values($1,$2,$3,now(),$4,$5,'{}',now())`,[id,t,msg,grp,src]);
await ins(1,A,'BROKER_SUBMITTED',false); await ins(2,A,'BROKER_SUBMITTED',false); await ins(3,A,'WHATSAPP',false); await ins(4,B,'BROKER_SUBMITTED',false);
const search=async()=>(await q(`select raw_id,sender_phone,sender_jid from broker_market_search($1::jsonb,'(?i)(bhk|sale|rent)',now()-interval '1 day',now()+interval '1 minute',21,null,null)`,[JSON.stringify([['lodha']])])).map(r=>r.raw_id);
const assert=(c,m)=>{if(!c){console.log('ASSERT FAIL',m);process.exit(1)}console.log('pass',m)};
assert((await search()).length===0,'private submitted posts are invisible to pool search');
await q(`select broker_submitted_post_set_share($1,1,$2,'broker-submitted-post-share-v1',true)`,[A,U]);
let s=await search(); assert(s.length===1&&s[0]===1,'only the shared post is searchable');
const row=(await q(`select * from broker_market_get(1)`))[0]; assert(row.sender_phone===null&&row.sender_jid===null,'shared post exposes no phone or jid');
assert((await q(`select * from broker_market_get(2)`)).length===0,'unshared post not gettable');
if(process.argv.includes('20261123150000_optional_source_contact_disclosure.sql')){assert((await q(`select broker_market_contact_allowed(1) as a`))[0].a===false,'shared submitted post never gets automatic contact disclosure');const w=await q(`select automatic_contacts from broker_market_get_with_contacts(1)`);assert(w[0].automatic_contacts===false,'get_with_contacts reports contacts off');}
// wrong tenant / wrong source cannot be shared
for (const [t,id] of [[B,1],[A,3],[A,4]]) { let failed=false; try{await q(`select broker_submitted_post_set_share($1,$2,$3,'broker-submitted-post-share-v1',true)`,[t,id,U])}catch(e){failed=true} assert(failed,`share refused tenant=${t.slice(-1)} id=${id}`);}
let bad=false; try{await q(`select broker_submitted_post_set_share($1,2,$2,'old',true)`,[A,U])}catch(e){bad=true} assert(bad,'wrong version refused');
let noact=false; try{await q(`select broker_submitted_post_set_share($1,2,null,'broker-submitted-post-share-v1',true)`,[A])}catch(e){noact=true} assert(noact,'share needs a member actor');
// text edit revokes
await q(`update raw_messages set message='Lodha 3 bhk for sale in Worli' where id=1`);
assert((await search()).length===0,'editing the text revokes the share');
// re-share then revoke
await q(`select broker_submitted_post_set_share($1,1,$2,'broker-submitted-post-share-v1',true)`,[A,U]); assert((await search()).length===1,'re-share works');
await q(`select broker_submitted_post_set_share($1,1,$2,'broker-submitted-post-share-v1',false)`,[A,U]); assert((await search()).length===0,'unshare removes it immediately');
// unrelated update (processed-like) does not revoke
await q(`select broker_submitted_post_set_share($1,1,$2,'broker-submitted-post-share-v1',true)`,[A,U]); await q(`update raw_messages set synced_at=now() where id=1`); assert((await search()).length===1,'non-content updates keep the share');
// delete cascades
await q(`delete from raw_messages where id=1`); assert((await q(`select * from broker_submitted_post_shares`)).length===0,'deleting the post removes its share row');
// anon cannot touch
console.log('done');
