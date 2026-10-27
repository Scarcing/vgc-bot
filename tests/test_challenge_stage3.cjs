'use strict';
const assert=require('assert/strict'),fs=require('fs'),path=require('path'),vm=require('vm'),{createRequire}=require('module');
const script=path.resolve(__dirname,'../tools/challenge_stage3.cjs'),events=[],sent=[];let socket;
class FakeSocket{constructor(){socket=this;this.handlers={};}addEventListener(n,f){this.handlers[n]=f;}send(m){sent.push(m);}close(){}frame(m){this.handlers.message({data:m});}}
const context={require:createRequire(script),module:{exports:{}},WebSocket:FakeSocket,process:{env:{},stdout:{write:l=>events.push(JSON.parse(l))}},URLSearchParams,AbortSignal,setTimeout,structuredClone};
vm.runInNewContext(fs.readFileSync(script,'utf8'),context,{filename:script});
const {handleCommand}=context.module.exports;
handleCommand({type:'connect',username:'babayagarte',mode:'direct-challenge',opponent:'mikumiku37',challengeLimit:3});
const fixtures=JSON.parse(fs.readFileSync(path.join(__dirname,'../research/stage3-fixtures.json'),'utf8'));
let count=0;
for(const [phase,msg] of Object.entries(fixtures)){
  handleCommand({type:'challenge',team:'prevalidated-packed-team'});assert.throws(()=>handleCommand({type:'challenge',team:'x'}),/limit/);
  const room=`battle-gen9championsvgc2026regmc-test${count++}`,raw=structuredClone(msg.evidence.request);
  raw.rqid=17;raw.noCancel=true;raw.side.name='babayagarte';
  const other=msg.seat==='p1'?'p2':'p1';
  socket.frame(`>${room}\n|init|battle\n|player|${msg.seat}|babayagarte\n|player|${other}|mikumiku37\n${msg.evidence.history.join('\n')}\n|request|${JSON.stringify(raw)}`);
  const first=events.filter(e=>e.type==='request').at(-1);
  assert.equal(first.observation.length,1152);assert(first.actions.every(a=>a.length===384));
  assert.deepEqual(JSON.parse(JSON.stringify(first.observation)),msg.observation,phase+' observation parity');
  assert.deepEqual(JSON.parse(JSON.stringify(first.actions)),msg.actions,phase+' action parity');
  assert.deepEqual(JSON.parse(JSON.stringify(first.action_classes)),msg.action_classes);
  handleCommand({type:'choose',room,id:first.id,index:0});assert(sent.at(-1).endsWith('|17'));
  socket.frame(`>${room}\n|inactive|Time left: 40 sec this turn\n|inactiveoff|Players ready\n|request|${JSON.stringify(raw)}`);
  const second=events.filter(e=>e.type==='request').at(-1);
  assert.deepEqual(second.observation,first.observation,'Clock UI must not change policy input');
  handleCommand({type:'choose',room,id:second.id,index:0});
  socket.frame(`>${room}\n|win|babayagarte`);
}
assert.throws(()=>handleCommand({type:'challenge',team:'x'}),/limit/);
assert.equal(sent.filter(s=>s.includes('/challenge mikumiku37, ')).length,3);assert(!sent.some(s=>s.includes('/search ')));
console.log('Passed: three serial direct challenges, target-opponent verification, local/live stage-three parity, request IDs and clock invariance.');
