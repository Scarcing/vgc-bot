const assert=require('assert/strict');
const fs=require('fs');
const path=require('path');
const vm=require('vm');
const {createRequire}=require('module');
const script=path.resolve(__dirname,'../tools/live_bridge.cjs');
const localRequire=createRequire(script);
const events=[],sent=[];
let ws;
class FakeSocket {
  constructor(){ws=this;this.handlers={};}
  addEventListener(name,fn){this.handlers[name]=fn;}
  send(message){sent.push(message);}
  close(){}
  frame(message){this.handlers.message({data:message});}
}
const context={require:localRequire,module:{exports:{}},WebSocket:FakeSocket,
  process:{env:{SHOWDOWN_PASSWORD:'test-only-password'},stdout:{write:line=>events.push(JSON.parse(line))}},
  URLSearchParams,AbortSignal,setTimeout,structuredClone,
  fetch:async()=>({ok:true,text:async()=>']{"assertion":"test-only-assertion"}'})};
vm.runInNewContext(fs.readFileSync(script,'utf8'),context,{filename:script});
const {handleCommand,normalizeRequest}=context.module.exports;
handleCommand({type:'connect',username:'TestUser',opponent:'mikumiku37'});
ws.frame('|challstr|4|sample-challenge');
ws.frame('|updateuser| TestUser|1|1');
ws.frame('|updatechallenges|{"challengeTo":null,"challengesFrom":{}}');
assert(events.some(e=>e.type==='logged_in'));
assert(events.some(e=>e.type==='challenge_update'));
handleCommand({type:'query_account'});
assert.equal(sent.at(-1),'|/cmd userdetails TestUser');
ws.frame('|queryresponse|userdetails|{"id":"testuser","userid":"testuser","group":" "}');
assert.equal(events.at(-1).type,'account_state');
assert.equal(events.at(-1).group,' ');
const eventCount=events.length;
ws.frame('|queryresponse|userdetails|{"userid":"someoneelse","group":" "}');
assert.equal(events.length,eventCount);
ws.frame('|queryresponse|userdetails|{"userid":"testuser","group":"‽"}');
assert.equal(events.at(-1).group,'‽');
for(let attempt=0;attempt<3;attempt++) {
  handleCommand({type:'challenge',team:'team-packed'});
  assert.throws(()=>handleCommand({type:'challenge',team:'team-packed'}),/limit/);
  const room=`battle-gen9championsvgc2026regmc-${attempt}`;
  const request={rqid:5,noCancel:true,teamPreview:true,maxChosenTeamSize:4,side:{id:'p1',name:'TestUser',pokemon:Array.from({length:6},(_,i)=>({ident:`p1: ${i}`,details:'Pikachu, L50',condition:'100/100',active:false}))}};
  ws.frame(`>${room}\n|init|battle\n|player|p1|TestUser\n|player|p2|mikumiku37\n|request|${JSON.stringify(request)}`);
  const e=events.filter(e=>e.type==='request').at(-1);
  assert.equal(e.choices.length,180);
  assert(sent.includes(`${room}|/rejectopenteamsheets`));
  handleCommand({type:'choose',room,id:e.id,index:0});
  assert(sent.at(-1).endsWith('|5'));
  assert.throws(()=>handleCommand({type:'choose',room,id:e.id,index:0}),/Stale/);
  ws.frame(`>${room}\n|win|mikumiku37`);
  const normalized=normalizeRequest(request,'p1');
  assert.equal(normalized.side.name,'Learner1');
  assert(!('rqid' in normalized));
  assert(!('noCancel' in normalized));
}
assert.throws(()=>handleCommand({type:'challenge',team:'team-packed'}),/limit/);
assert.equal(sent.filter(s=>s.includes('/challenge ')).length,3);
assert(!JSON.stringify(events).includes('test-only-password'));
assert(!JSON.stringify(events).includes('test-only-assertion'));
ws.frame('|popup|Your IP is currently locked due to being a proxy.');
assert.equal(events.at(-1).type,'service_blocked');
console.log('Passed: login framing, CTS refusal, request normalization, rqid, stale orders, one active challenge, three-attempt cap and credential redaction.');
