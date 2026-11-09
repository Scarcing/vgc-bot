'use strict';
const assert=require('assert/strict'),fs=require('fs'),path=require('path'),vm=require('vm'),{createRequire}=require('module');
const script=path.resolve(__dirname,'../tools/challenge_batch4.cjs'),events=[],sent=[];
let socket,now=1000000,serial=0;const timers=new Map();
class ClockDate extends Date{static now(){return now;}}
function advance(ms){const end=now+ms;while(true){const due=[...timers].filter(([,v])=>v.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!due)break;now=due[1].at;timers.delete(due[0]);due[1].fn();}now=end;}
class FakeSocket{constructor(){socket=this;this.handlers={};}addEventListener(n,f){this.handlers[n]=f;}send(m){sent.push({at:now,m});}close(){}frame(m){this.handlers.message({data:m});}}
const math=Object.create(Math);math.random=()=>.5;
const context={require:createRequire(script),module:{exports:{}},WebSocket:FakeSocket,process:{env:{},stdout:{write:l=>events.push(JSON.parse(l))},exit(){}},
  URLSearchParams,AbortSignal,structuredClone,Date:ClockDate,Math:math,setTimeout:(fn,ms)=>{timers.set(++serial,{fn,at:now+ms});return serial;},clearTimeout:id=>timers.delete(id)};
vm.runInNewContext(fs.readFileSync(script,'utf8'),context,{filename:script});
const {handleCommand}=context.module.exports;
const deadline=now+3600000;
handleCommand({type:'connect',username:'babayagarte',mode:'stage4-challenge-batch',opponent:'pokefanx0',challengeLimit:3,deadlineUnix:deadline/1000});
const fixtures=JSON.parse(fs.readFileSync(path.join(__dirname,'../research/stage4-fixtures.json'),'utf8'));
let count=0;
for(const [phase,msg] of Object.entries(fixtures)){
  handleCommand({type:'challenge',team:'packed'});
  assert.throws(()=>handleCommand({type:'challenge',team:'packed'}),/limit/);
  assert.throws(()=>handleCommand({type:'search',team:'packed'}),/Unsupported/);
  const room=`battle-gen9championsvgc2026regmc-test${count++}`,raw=structuredClone(msg.evidence.request);
  raw.rqid=17;raw.noCancel=true;raw.side.name='babayagarte';const other=msg.seat==='p1'?'p2':'p1';
  const began=now,beforeTimers=sent.filter(s=>s.m.includes('/timer on')).length;
  socket.frame(`>${room}\n|init|battle\n|player|${msg.seat}|babayagarte\n|player|${other}|pokefanx0\n${msg.evidence.history.join('\n')}\n|request|${JSON.stringify(raw)}`);
  const request=events.filter(e=>e.type==='request').at(-1);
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
assert.equal(count,3);
assert.throws(()=>handleCommand({type:'challenge',team:'packed'}),/limit/);
assert.throws(()=>handleCommand({type:'search',team:'packed'}),/Unsupported/);
assert.equal(sent.filter(s=>s.m.includes('/challenge pokefanx0, ')).length,3);
assert(!sent.some(s=>s.m.includes('/search ')));
const config=JSON.parse(fs.readFileSync(path.join(__dirname,'../configs/pokefanx0-20261029.json'),'utf8'));
const packs=[];
for(const teamPath of config.team_paths){
 const team=JSON.parse(fs.readFileSync(path.join(__dirname,'..',teamPath),'utf8'));
 handleCommand({type:'validate_team',team:team.packed});packs.push(team.packed);
}
assert.equal(new Set(packs).size,3);
assert.equal(events.filter(e=>e.type==='team_validated').length,3);
assert.equal(events.filter(e=>e.type==='fatal').length,0);
console.log('Passed: exactly three serial pokefanx0 challenges, no ladder, three legal distinct full-spread teams, Stage 4 feature parity and choice/timer delays.');
