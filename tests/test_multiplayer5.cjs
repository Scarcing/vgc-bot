'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),{spawn}=require('node:child_process'),readline=require('node:readline');
const {createService,swapSeats,swapRequest,reviewRecord}=require('../tools/web_battle5.cjs'),features=require('../tools/live_stage5_features.cjs');
const {Teams}=require('../vendor/pokemon-showdown/dist/sim');
const teams=JSON.parse(fs.readFileSync('artifacts/serving-stage5/teams.json'));
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function main(){
  assert.equal(swapSeats('|switch|p2a: A|A|100/100'),'|switch|p1a: A|A|100/100');
  assert.equal(swapRequest({side:{id:'p2',pokemon:[{ident:'p2: A'}]}}).side.id,'p1');
  const worker=spawn(process.env.PYTHON||'python3',['-m','vgc_pipeline.web_policy5'],{stdio:['pipe','pipe','inherit']});let ready=false,resources=true;
  const service=createService({teams:teams.slice(0,3),ready:()=>ready,resources:()=>resources,infer:msg=>worker.stdin.write(JSON.stringify(msg)+'\n')});
  readline.createInterface({input:worker.stdout}).on('line',line=>{const msg=JSON.parse(line);if(msg.type==='ready')ready=true;else service.botChoice(msg);});
  const paste=i=>Teams.export(Teams.unpack(teams[i].packed),{useStatPoints:true});
  try{
    const until=Date.now()+120000;while(!ready){assert(Date.now()<until);await pause(20);}
    const sender={id:'sender-id',username:'sender'},recipient={id:'recipient-id',username:'recipient'},stranger={id:'stranger-id',username:'stranger'};
    const addressed=service.create('sender',paste(0),false,false,{mode:'pvp',identity:sender,target:recipient});
    assert.equal(addressed.targetUsername,'recipient');assert(!('code' in addressed));
    const addressedCode=service.inbox(recipient)[0].code;assert.equal(service.inbox(sender).length,0);assert.equal(service.inbox(null).length,0);
    assert.equal(service.status('recipient',recipient).incoming[0].from,'sender');
    assert.throws(()=>service.create('stranger',paste(1),false,false,{mode:'pvp',code:addressedCode,identity:stranger}),e=>e.status===403);
    assert.throws(()=>service.create('anonymous',paste(1),false,false,{mode:'pvp',code:addressedCode}),e=>e.status===403);
    assert.throws(()=>service.decline('stranger',addressedCode,stranger),e=>e.status===404);
    service.decline('recipient',addressedCode,recipient);assert.equal(service.inbox(recipient).length,0);assert.match(service.status('sender').message,/declined/);
    service.create('sender',paste(0),false,false,{mode:'pvp',identity:sender,target:recipient});const accepted=service.inbox(recipient)[0].code;
    assert.equal(service.create('recipient',paste(1),false,true,{mode:'pvp',identity:recipient,code:accepted}).state,'playing');assert.equal(service.inbox(recipient).length,0);
    assert.equal(service.status('recipient').opponentName,'sender');assert.equal(service.status('sender').opponentName,'recipient');service.cancel('recipient');
    for(let i=0;i<4;i++)service.create('sender'+i,paste(0),false,false,{mode:'pvp',identity:{id:'sender'+i,username:'sender'+i},target:recipient});
    assert.throws(()=>service.create('overflow-sender',paste(0),false,false,{mode:'pvp',identity:sender,target:recipient}),e=>e.status===429);
    for(let i=0;i<4;i++)service.cancel('sender'+i);assert.equal(service.inbox(recipient).length,0);
    const host=service.create('alice',paste(0),false,false,{mode:'pvp'});assert.equal(host.state,'waiting');assert.match(host.code,/^[a-f0-9]{32}$/);
    assert.equal(service.status('outsider').state,'idle');assert.throws(()=>service.choose('outsider',1,0),/No active/);
    assert.throws(()=>service.create('alice',paste(1),false,true,{mode:'pvp',code:host.code}),/already|Another player/);
    assert.throws(()=>service.create('bad',paste(1),false,true,{mode:'pvp',code:'bad'}),/valid challenge/);
    service.create('bob',paste(1),false,true,{mode:'pvp',code:host.code});assert.equal(service.status('alice').state,'playing');
    assert.throws(()=>service.create('eve',paste(2),false,true,{mode:'pvp',code:host.code}),/expired|joined/);
    assert.throws(()=>service.setIntentions('alice',true),/against Tinkaton only/);
    const games=new Map(['alice','bob'].map(owner=>[owner,{view:features.createView(),known:0,decisions:0}]));
    while([...games.keys()].some(owner=>service.status(owner).state!=='finished')){
      assert(Date.now()<until,'Multiplayer battle timeout');
      for(const [owner,game] of games){const state=service.status(owner),req=state.request;if(state.state!=='playing'||!req)continue;
        assert.equal(state.mode,'pvp');assert.equal(req.raw.side.id,'p1');assert(!('intentions' in state));
        assert(!('analysis' in state));assert.equal(state.opponentName,owner==='alice'?'Player 2':'Player 1');
        if(owner==='alice')assert(!('advice' in state));else if(!req.raw.teamPreview&&!state.advice)continue;
        for(const line of state.log.slice(game.known))features.update(game.view,line);game.known=state.log.length;
        const encoded=features.encode(game.view,req.raw),best=encoded.tactical.reduce((a,x,i)=>x.score>encoded.tactical[a].score?i:a,0),index=req.choices.indexOf(encoded.choices[best]);assert(index>=0);
        if(state.advice){assert.equal(state.advice.requestId,req.id);assert(state.advice.slots.every(slot=>state.ownTeam.some(mon=>mon.details.split(',')[0]===slot.pokemon)));}
        service.choose(owner,req.id,index);game.decisions++;
      }
      await pause(10);
    }
    while(['alice','bob'].some(owner=>service.status(owner).analysis.state==='pending')){assert(Date.now()<until);await pause(10);}
    for(const [owner,game] of games){const end=service.status(owner);assert.equal(end.analysis.turns.length,game.decisions-1);assert(end.analysis.turns.length>0);
      for(const row of end.analysis.turns){assert(!row.pending);assert(row.chosen.length);assert(row.recommended.length);assert(row.chosenProbability>=0&&row.chosenProbability<=1);assert(row.difference>=0&&row.difference<=1);}
      assert(end.log.some(l=>/^\|(win|tie)\b/.test(l)));assert(!('analysis' in service.download(owner)));assert(!('advice' in service.download(owner)));
    }
    const closed=service.create('cancel-host',paste(0),false,false,{mode:'pvp'});service.cancel('cancel-host');assert.throws(()=>service.create('late',paste(1),false,false,{mode:'pvp',code:closed.code}),/expired/);
    resources=false;const queued=service.create('queue-host',paste(0),false,false,{mode:'pvp'});service.create('queue-peer',paste(1),false,false,{mode:'pvp',code:queued.code});assert.equal(service.status('queue-peer').state,'queued');service.cancel('queue-host');assert.equal(service.status('queue-peer').state,'cancelled');
    const oldNow=Date.now;let expired;try{expired=service.create('expire',paste(0),false,false,{mode:'pvp'});Date.now=()=>oldNow()+600001;assert.throws(()=>service.create('too-late',paste(1),false,false,{mode:'pvp',code:expired.code}),/expired/);service.tick();assert.equal(service.status('expire').state,'idle');}finally{Date.now=oldNow;}
    resources=true;
    for(let i=0;i<2;i++){const h=service.create('cap-host'+i,paste(0),false,false,{mode:'pvp'});service.create('cap-peer'+i,paste(1),false,true,{mode:'pvp',code:h.code});}
    service.create('cap-bot0',paste(0));service.create('cap-bot1',paste(1));
    const fifth=service.create('fifth-host',paste(0),false,false,{mode:'pvp'});service.create('fifth-peer',paste(1),false,true,{mode:'pvp',code:fifth.code});
    assert.equal(service.status('fifth-peer').state,'queued');assert.equal(service.status('fifth-peer').position,1);assert.equal(service.status('fifth-host').position,1);
    for(let i=0;i<3;i++)assert.equal(service.create('queue-bot'+i,paste(i)).state,'queued');
    assert.throws(()=>service.create('overflow',paste(0)),e=>e.status===429);
    service.cancel('cap-peer0');assert.equal(service.status('cap-host0').state,'finished');service.tick();assert.equal(service.status('fifth-peer').state,'playing');
    console.log('Real two-player full battle, independent advice, own-side views, post-game analysis with advice off, invitation ownership/reuse/expiry and queued cancellation passed');
  }finally{service.fail();worker.kill();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
