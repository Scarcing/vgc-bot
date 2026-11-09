'use strict';
const assert=require('assert/strict'),fs=require('fs'),path=require('path'),vm=require('vm'),{createRequire}=require('module');
const script=path.resolve(__dirname,'../tools/live_v5.cjs'),events=[],sent=[];
let socket,now=1000000,serial=0;const timers=new Map();
class ClockDate extends Date{static now(){return now;}}
function advance(ms){const end=now+ms;while(true){const due=[...timers].filter(([,v])=>v.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!due)break;now=due[1].at;timers.delete(due[0]);due[1].fn();}now=end;}
class FakeSocket{constructor(){socket=this;this.handlers={};}addEventListener(n,f){this.handlers[n]=f;}send(m){sent.push({at:now,m});}close(){}frame(m){this.handlers.message({data:m});}}
const math=Object.create(Math);math.random=()=>.5;
const context={__dirname:path.dirname(script),require:createRequire(script),module:{exports:{}},WebSocket:FakeSocket,process:{env:{},stdout:{write:l=>events.push(JSON.parse(l))},exit(){}},
  URLSearchParams,AbortSignal,structuredClone,Date:ClockDate,Math:math,setTimeout:(fn,ms)=>{timers.set(++serial,{fn,at:now+ms});return serial;},clearTimeout:id=>timers.delete(id)};
vm.runInNewContext(fs.readFileSync(script,'utf8'),context,{filename:script});
const {handleCommand}=context.module.exports;
const deadline=now+3600000;
handleCommand({type:'connect',username:'babayagarte',mode:'stage5-ladder-window',challengeLimit:100000,deadlineUnix:deadline/1000});
const fixtures=JSON.parse(fs.readFileSync(path.join(__dirname,'../research/stage4-fixtures.json'),'utf8'));
let count=0;
for(const [phase,msg] of Object.entries(fixtures)){
  handleCommand({type:'search',team:'packed'});
  assert.throws(()=>handleCommand({type:'search',team:'packed'}),/limit/);
  const room=`battle-gen9championsvgc2026regmc-test${count++}`,raw=structuredClone(msg.evidence.request);
  raw.rqid=17;raw.noCancel=true;raw.side.name='babayagarte';const other=msg.seat==='p1'?'p2':'p1';
  const began=now,beforeTimers=sent.filter(s=>s.m.includes('/timer on')).length;
  socket.frame(`>${room}\n|init|battle\n|player|${msg.seat}|babayagarte\n|player|${other}|OtherUser\n${msg.evidence.history.join('\n')}\n|request|${JSON.stringify(raw)}`);
  const request=events.filter(e=>e.type==='request').at(-1);
  assert(request.tactical_corrected.length===request.choices.length);assert(request.beliefs);assert(request.evidence.request);
  assert.equal(request.observation.length,3073);assert(request.actions.every(a=>a.length===468));
  assert.deepEqual(JSON.parse(JSON.stringify(request.observation)),msg.observation,phase+' observation parity');
  assert.deepEqual(JSON.parse(JSON.stringify(request.actions)),msg.actions,phase+' action parity');
  assert.deepEqual(JSON.parse(JSON.stringify(request.action_classes)),msg.action_classes);
  const choicesBefore=sent.filter(s=>s.m.includes('/choose ')).length;
  handleCommand({type:'choose',room,id:request.id,index:0});
  advance(2999);assert.equal(sent.filter(s=>s.m.includes('/timer on')).length,beforeTimers);
  advance(1);assert.equal(sent.filter(s=>s.m.includes('/timer on')).length,beforeTimers+1);
  advance(6999);assert.equal(sent.filter(s=>s.m.includes('/choose ')).length,choicesBefore);
  advance(1);assert.equal(sent.filter(s=>s.m.includes('/choose ')).length,choicesBefore+1);
  assert.equal(sent.filter(s=>s.m.includes('/choose ')).at(-1).at-began,10000);assert(sent.at(-1).m.endsWith('|17'));
  socket.frame(`>${room}\n|win|babayagarte`);
}
// An opponent-started timer prevents a redundant request. Ladder uses the same serial scheduler.
handleCommand({type:'search',team:'packed'});
const room='battle-gen9championsvgc2026regmc-ladder';
const timerCount=sent.filter(s=>s.m.includes('/timer on')).length;
socket.frame(`>${room}\n|player|p1|babayagarte\n|player|p2|OtherUser\n|inactive|Battle timer is ON: inactive players will automatically lose.`);
advance(3000);assert.equal(sent.filter(s=>s.m.includes('/timer on')).length,timerCount);
assert.throws(()=>handleCommand({type:'search',team:'packed'}),/limit/);
socket.frame(`>${room}\n|win|OtherUser`);
// More than three games are supported; exactly ten is tracked by Python completed results.
for(let i=count;i<10;i++){
  handleCommand({type:'search',team:'packed'});
  const r=`battle-gen9championsvgc2026regmc-more${i}`;
  socket.frame(`>${r}\n|player|p1|babayagarte\n|player|p2|OtherUser\n|win|OtherUser`);
}
assert.equal(sent.filter(s=>s.m.includes('/search ')).length,11);assert(!sent.some(s=>s.m.includes('/challenge ')));
handleCommand({type:'search',team:'packed'});
const endRoom='battle-gen9championsvgc2026regmc-deadline';
socket.frame(`>${endRoom}\n|player|p1|babayagarte\n|player|p2|OtherUser`);
advance(deadline-now);
assert(sent.some(s=>s.m===endRoom+'|/forfeit'&&s.at===deadline));
assert.throws(()=>handleCommand({type:'search',team:'packed'}),/deadline/);
assert.equal(events.filter(e=>e.type==='fatal').length,0,JSON.stringify(events.filter(e=>e.type==='fatal')));
console.log('Passed: frozen feature parity plus mechanics/beliefs, serial ladder, no challenges, choice waits, timer and absolute cutoff.');
