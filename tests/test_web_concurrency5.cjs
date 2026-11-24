'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),{spawn}=require('node:child_process'),readline=require('node:readline');
const {createService}=require('../tools/web_battle5.cjs');
const features=require('../tools/live_stage5_features.cjs');
const {Teams}=require('../vendor/pokemon-showdown/dist/sim');
const teams=JSON.parse(fs.readFileSync('artifacts/serving-stage5/teams.json'));
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));

async function main(){
  const worker=spawn(process.env.PYTHON||'python3',['-m','vgc_pipeline.web_policy5'],{stdio:['pipe','pipe','inherit']});
  let ready=false,resources=false,primary=false,workerError=null,promoted=false;
  const live=new Set(),released=new Set(),owners=['alice','bob','carol','dave'],waiting=['fifth','sixth','seventh','eighth'];
  const service=createService({teams:teams.slice(0,4),ready:()=>ready,resources:()=>resources,primaryBusy:()=>primary,infer:msg=>{
    if(msg.type==='start'){assert(!live.has(msg.battle));live.add(msg.battle);assert(live.size<=4);}
    else if(msg.type==='release'){assert(live.delete(msg.battle));released.add(msg.battle);}
    else assert(live.has(msg.battle));
    worker.stdin.write(JSON.stringify(msg)+'\n');
  }});
  readline.createInterface({input:worker.stdout}).on('line',line=>{
    try{
      const msg=JSON.parse(line);if(msg.type==='ready'){ready=true;return;}
      assert(live.has(msg.battle)||released.has(msg.battle));
      // Delayed replies after cancellation, and unknown routing IDs, are harmless.
      service.botChoice({...msg,battle:'unknown'});
      service.botChoice(msg);
    }catch(error){workerError=error;}
  });
  worker.on('error',error=>{workerError=error;});
  const games=new Map(owners.map(owner=>[owner,{view:features.createView(),previous:[],decisions:0}]));
  try{
    const until=Date.now()+180000;
    while(!ready){if(workerError)throw workerError;assert(Date.now()<until,'Policy startup timeout');await pause(20);}
    const paste=i=>Teams.export(Teams.unpack(teams[i].packed),{useStatPoints:true});
    owners.forEach((owner,i)=>assert.equal(service.create(owner,paste(i),false,true).state,'queued'));
    assert.throws(()=>service.create('overflow',paste(0)),error=>error.status===429);
    resources=true;primary=true;service.tick();assert.equal(live.size,0);
    primary=false;service.tick();assert.equal(live.size,4);
    owners.forEach(owner=>assert.equal(service.status(owner).state,'playing'));
    assert.throws(()=>service.create('alice',paste(0)),/already/);
    waiting.forEach(owner=>assert.equal(service.create(owner,paste(0)).state,'queued'));
    assert.throws(()=>service.create('ninth',paste(0)),error=>error.status===429);
    assert.throws(()=>service.choose('fifth',1,0),/No active/);
    assert.throws(()=>service.download('fifth'),/Finish/);
    for(const owner of waiting.slice(1))assert.equal(service.cancel(owner).state,'idle');
    while(owners.some(owner=>service.status(owner).state!=='finished')){
      if(workerError)throw workerError;
      assert(Date.now()<until,'Four concurrent full battles timed out');
      service.tick();
      const all=[...owners,'fifth'].map(owner=>service.status(owner));
      assert(all.filter(s=>s.state==='playing').length<=4);
      if(service.status('fifth').state==='playing'){
        promoted=true;service.cancel('fifth');
        // A pending reply may still arrive; it must not reach another match.
      }
      for(const owner of owners){
        const state=service.status(owner),game=games.get(owner),req=state.request;
        if(state.state!=='playing'||!req)continue;
        if(!req.raw.teamPreview&&!state.advice)continue;
        if(state.advice){assert.equal(state.advice.requestId,req.id);assert.equal(state.advice.turn,state.turn);}
        assert.equal(req.raw.side.id,'p1');assert(!('p2' in req.raw));
        assert(!JSON.stringify(state).includes(teams[0].packed));
        let overlap=Math.min(game.previous.length,state.log.length);
        while(overlap&&!game.previous.slice(-overlap).every((line,i)=>line===state.log[i]))overlap--;
        for(const line of state.log.slice(overlap))features.update(game.view,line);
        game.previous=state.log.slice();
        const encoded=features.encode(game.view,req.raw);
        const best=encoded.tactical.reduce((best,x,i)=>x.score>encoded.tactical[best].score?i:best,0);
        const index=req.choices.indexOf(encoded.choices[best]);assert(index>=0);
        assert.throws(()=>service.choose(owner,-1,index),/turn changed/);
        service.choose(owner,req.id,index);game.decisions++;assert(game.decisions<=300);
      }
      await pause(10);
    }
    service.tick();
    if(service.status('fifth').state==='playing'){promoted=true;service.cancel('fifth');}
    assert(promoted,'A queued battle should start in a freed slot');
    for(const owner of owners){
      const result=service.download(owner);assert(result.log.some(line=>line.startsWith('|win|')||line==='|tie'));
    }
    assert.equal(live.size,0);assert.equal(released.size,5);
    // Worker failure closes every active match and prevents new admissions.
    owners.forEach((owner,i)=>assert.equal(service.create(owner,paste(i)).state,'playing'));
    service.fail();assert.equal(live.size,4); // Dead-worker cleanup sends no further pipe writes.
    owners.forEach(owner=>assert.equal(service.status(owner).state,'finished'));
    assert.equal(service.status('new').available,false);
    assert.throws(()=>service.create('new',paste(0)),error=>error.status===503);
    console.log('Four simultaneous full battles completed:',Object.fromEntries([...games].map(([owner,g])=>[owner,g.decisions])));
    console.log('Global four-match cap, four queue slots, promotion, independent routing, cleanup, worker failure and priority gates passed');
  }finally{service.fail();worker.kill();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
