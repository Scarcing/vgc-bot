 'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const {Battle,createService,publicSheet}=require('../tools/web_battle5.cjs');
const {Teams}=require('../vendor/pokemon-showdown/dist/sim');
const teams=JSON.parse(fs.readFileSync('artifacts/serving-stage5/teams.json')).slice(0,3);
const paste=i=>Teams.export(Teams.unpack(teams[i].packed),{useStatPoints:true});
const wait=async fn=>{const deadline=Date.now()+10000;while(!fn()){assert(Date.now()<deadline,'Timed out');await new Promise(r=>setTimeout(r,5));}};
function fixture(){
  const battles=[],messages=[];let service;
  class Capture extends Battle{constructor(...args){super(...args);this.sourceTeams=[args[0],args[1].packed];battles.push(this);}}
  service=createService({teams,resources:()=>true,BattleType:Capture,infer:msg=>{
    messages.push(msg);
    if(msg.observation){assert.equal(msg.observation.length,3241);assert(msg.observation.every(Number.isFinite));assert(msg.actions.every(a=>a.length===532&&a.every(Number.isFinite)));
      setImmediate(()=>service.botChoice({...msg,observation:undefined,actions:undefined,type:msg.type==='advice'?'advice':'choice',index:0,probabilities:msg.actions.map(()=>1/msg.actions.length)}));}
  }});
  return {service,battles,messages};
}
function sheetSafe(s){
  assert.deepEqual(Object.keys(s).sort(),['ability','item','moves','name','nature','species']);assert.equal(s.moves.length,4);
  for(const k of ['evs','ivs','stats','statPoints','condition','selected','maxhp'])assert(!(k in s));
}
test('BO3 keeps teams, archives all three games by owner, stops at two wins, and resets policy memory',async()=>{
  const {service:s,battles,messages}=fixture();s.create('alice',paste(0),true,true,{bestOf:3});
  await wait(()=>s.status('alice').request);
  let state=s.status('alice');assert.equal(state.series.game,1);assert.equal(state.openSheets.p2.length,6);state.openSheets.p2.forEach(sheetSafe);
  const first=battles[0],firstKey=state.battleKey;
  s.choose('alice',state.request.id,0,firstKey);await wait(()=>first.botView.context.turn===1);
  assert(first.botView.context.sheet);assert(first.playerView.context.sheet);
  assert.throws(()=>s.create('alice',paste(0),false,false,{bestOf:3}),/already/);
  first.channels.omniscient.write('>forcewin p1');await wait(()=>battles.length===2);
  state=s.status('alice');assert.deepEqual(state.series.score,{you:1,opponent:0});assert.equal(state.series.game,2);
  assert.throws(()=>s.choose('alice',1,0,firstKey),/game changed/);
  assert.equal(s.gameView('alice',1).state,'finished');assert.equal(s.gameView('alice',1).archivedGame,1);assert(s.download('alice',1).log.some(l=>l==='|win|You'));
  assert.throws(()=>s.gameView('outsider',1),e=>e.status===404);assert.throws(()=>s.gameView('alice',2),e=>e.status===404);
  battles[1].channels.omniscient.write('>forcewin p2');await wait(()=>battles.length===3);
  assert.deepEqual(s.status('alice').series.score,{you:1,opponent:1});battles[2].channels.omniscient.write('>forcewin p1');
  await wait(()=>s.status('alice').series.complete);state=s.status('alice');assert.deepEqual(state.series.score,{you:2,opponent:1});assert.equal(state.series.games.length,3);assert.equal(battles.length,3);
  for(const b of battles)assert.deepEqual(b.sourceTeams,first.sourceTeams);
  assert.deepEqual(messages.filter(m=>['start','release'].includes(m.type)).map(m=>m.type),['start','release','start','release','start','release']);
  for(const g of [1,2,3])assert.equal(s.gameView('alice',g).analysis.state,'complete');
  s.cancel('alice');assert.equal(s.status('alice').state,'idle');
});
test('human host controls BO3, sheets and scores swap seats, 2–0 ends in two games',async()=>{
  const {service:s,battles}=fixture(),host=s.create('host',paste(0),false,true,{mode:'pvp',bestOf:3});assert.equal(host.bestOf,3);
  s.create('guest',paste(1),false,true,{mode:'pvp',bestOf:1,code:host.code});await wait(()=>s.status('guest').request);
  const a=s.status('host'),b=s.status('guest');assert.deepEqual(a.openSheets.p2,b.openSheets.p1);assert.deepEqual(b.openSheets.p2,a.openSheets.p1);
  assert.equal(b.series.bestOf,3);a.openSheets.p2.forEach(sheetSafe);
  battles[0].channels.omniscient.write('>forcewin p2');await wait(()=>battles.length===2);assert.deepEqual(s.status('guest').series.score,{you:1,opponent:0});
  battles[1].channels.omniscient.write('>forcewin p2');await wait(()=>s.status('host').series.complete);
  assert.equal(battles.length,2);assert.deepEqual(s.status('guest').series.score,{you:2,opponent:0});assert.equal(s.gameView('host',1).series.games[0].result,'Lost');assert.equal(s.gameView('guest',1).series.games[0].result,'Won');
  assert(!('openSheets' in s.download('guest',1)));assert(!('analysis' in s.download('guest',1)));
});
test('BO1 remains private; BO3 shares the four-slot limit and forfeit ends the set',async()=>{
  const {service:s,battles}=fixture();s.create('bo1',paste(0));assert(!('openSheets' in s.status('bo1')));assert(!('series' in s.status('bo1')));
  for(let i=0;i<3;i++)s.create('set'+i,paste(0),false,false,{bestOf:3});assert.equal(battles.length,4);
  assert.equal(s.create('queued',paste(0),false,false,{bestOf:3}).state,'queued');
  s.cancel('set0');await wait(()=>s.status('set0').series.complete);assert(s.status('set0').series.cancelled);assert.equal(s.status('set0').series.games.length,1);
  s.tick();assert.equal(s.status('queued').state,'playing');
  s.fail();await wait(()=>s.status('queued').series.complete);assert.equal(battles.length,5);
  assert.throws(()=>s.create('bad',paste(0),false,false,{bestOf:2}),/best of/);
});
test('public sheet construction is an allowlist, including nature but no spread values',()=>{
  const sheets=publicSheet(teams[0].packed);sheets.forEach(sheetSafe);
  assert.deepEqual(sheets.map(x=>x.nature),Teams.unpack(teams[0].packed).map(x=>x.nature||'Serious'));
});
