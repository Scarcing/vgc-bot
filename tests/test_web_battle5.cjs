'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),{spawn}=require('node:child_process'),readline=require('node:readline');
const {createService,Battle,EffectTimers,importTeamInput}=require('../tools/web_battle5.cjs');
const features=require('../tools/live_stage5_features.cjs');
const {Teams}=require('../vendor/pokemon-showdown/dist/sim');
const teams=JSON.parse(fs.readFileSync('artifacts/serving-stage5/teams.json'));
async function main(){
  const timers=new EffectTimers(),own=[{ident:'p1: Pelipper',item:'Sitrus Berry'},{ident:'p1: Rillaboom',item:'Terrain Extender'}];
  timers.event('|-weather|RainDance|[from] ability: Drizzle|[of] p1a: Pelipper',own);assert.equal(timers.view()[0].max,5);
  timers.event('|upkeep');assert.equal(timers.view()[0].min,4);
  timers.event('|-weather|RainDance|[upkeep]');assert.equal(timers.view()[0].min,4);
  timers.event('|-weather|RainDance|[from] ability: Drizzle|[of] p2a: Pelipper',own);assert.deepEqual([timers.view()[0].min,timers.view()[0].max],[5,8]);
  for(let n=0;n<5;n++)timers.event('|upkeep');assert.deepEqual([timers.view()[0].min,timers.view()[0].max],[3,3]);
  timers.event('|-weather|none');assert.equal(timers.view().length,0);
  timers.event('|-fieldstart|move: Grassy Terrain|[from] ability: Grassy Surge|[of] p1b: Rillaboom',own);assert.equal(timers.view()[0].max,8);
  timers.event('|-fieldstart|move: Trick Room');timers.event('|upkeep');assert.equal(timers.view().find(t=>t.label==='Trick Room').min,4);
  timers.event('|-fieldend|move: Trick Room');assert.equal(timers.view().length,1);
  timers.event('|-sidestart|p2: Tinkaton|Tailwind');assert.equal(timers.view().find(t=>t.label.includes('Tailwind')).max,4);
  const paste=Teams.export(Teams.unpack(teams[0].packed),{useStatPoints:true});
  assert((await importTeamInput(paste)).paste.includes('Ability:'));
  let fetches=0;
  const mock=async(url,options)=>{fetches++;assert.equal(url,'https://pokepast.es/1234567890abcdef/json');assert.equal(options.redirect,'error');return new Response(JSON.stringify({paste,title:'Test team'}));};
  assert.equal((await importTeamInput('https://pokepast.es/1234567890abcdef',mock)).title,'Test team');
  for(const url of ['http://pokepast.es/1234567890abcdef','https://127.0.0.1/1234567890abcdef','https://pokepast.es.evil.test/1234567890abcdef','https://user:pass@pokepast.es/1234567890abcdef'])await assert.rejects(()=>importTeamInput(url,mock),/HTTPS link/);
  assert.equal(fetches,1);await assert.rejects(()=>importTeamInput('not a team'),/six/);
  await assert.rejects(()=>importTeamInput('https://pokepast.es/1234567890abcdef',async()=>new Response('x'.repeat(100001))),/Could not read/);
  const fixture=Object.assign(Object.create(Battle.prototype),{log:[],preview:{p1:[],p2:[]},field:{p1:[],p2:[]},state:'playing',lastAction:Date.now()});
  fixture.publicEvent('|-fieldstart|move: Grassy Terrain');fixture.publicEvent('|-fieldstart|move: Trick Room');fixture.publicEvent('|-fieldend|move: Trick Room');
  assert.equal(fixture.terrain,'move: Grassy Terrain');assert.deepEqual(fixture.effects,['move: Grassy Terrain']);
  for(let n=1;n<=700;n++)fixture.publicEvent('|turn|'+n);
  assert.equal(fixture.log.length,703);assert.equal(fixture.view().log.length,600);
  const worker=spawn(process.env.PYTHON||'python3',['-m','vgc_pipeline.web_policy5'],{stdio:['pipe','pipe','inherit']});
  const infer=msg=>worker.stdin.write(JSON.stringify(msg)+'\n');
  let ready=false,resources=false,primary=false;
  const service=createService({teams:teams.slice(0,2),infer,ready:()=>ready,resources:()=>resources,primaryBusy:()=>primary});
  readline.createInterface({input:worker.stdout}).on('line',line=>{const msg=JSON.parse(line);if(msg.type==='ready')ready=true;else service.botChoice(msg);});
  try{
    const until=Date.now()+120000;while(!ready){if(Date.now()>until)throw Error('Policy startup timed out');await new Promise(r=>setTimeout(r,20));}
    const paste=Teams.export(Teams.unpack(teams[0].packed),{useStatPoints:true});
    assert.equal(service.create('alice',paste).state,'queued');assert.equal(service.status('bob').state,'idle');
    assert.throws(()=>service.create('alice',paste),/already/);assert.throws(()=>service.create('invalid','not a team'),/six/);
    resources=true;primary=true;service.tick();assert.equal(service.status('alice').state,'queued');primary=false;service.tick();
    assert.equal(service.status('alice').state,'playing');assert.equal(service.create('bob',paste).state,'queued');
    assert.throws(()=>service.choose('bob',1,0),/No active/);assert.equal(service.status('bob').request,undefined);
    const view=features.createView();let previous=[],decisions=0;
    while(Date.now()<until){
      const state=service.status('alice');
      assert(!JSON.stringify(state).includes(teams[1].packed));
      if(state.state==='finished'){console.log('Web battle completed with frozen Stage 5:',decisions,'human decisions');break;}
      const req=state.request;
      if(req){
        let overlap=Math.min(previous.length,state.log.length);while(overlap&&!previous.slice(-overlap).every((line,i)=>line===state.log[i]))overlap--;
        for(const line of state.log.slice(overlap))features.update(view,line);previous=state.log.slice();
        assert.equal(req.raw.side.id,'p1');assert([4,6].includes(req.raw.side.pokemon.length));assert(!('p2' in req.raw));
        assert.equal(state.ownTeam.length,req.raw.side.pokemon.length);
        assert(state.ownTeam.every(mon=>mon.types.length&&mon.moves.every(move=>move.name&&move.description)&&Number.isFinite(mon.stats.atk)));
        assert.throws(()=>service.download('bob'),/Finish/);
        const encoded=features.encode(view,req.raw);const best=encoded.tactical.reduce((best,x,i)=>x.score>encoded.tactical[best].score?i:best,0);
        const index=req.choices.indexOf(encoded.choices[best]);assert(index>=0);
        assert.throws(()=>service.choose('alice',-1,index),/turn changed/);service.choose('alice',req.id,index);decisions++;
        if(decisions>300)throw Error('Battle did not finish');
      }
      await new Promise(r=>setTimeout(r,10));
    }
    assert.equal(service.status('alice').state,'finished');assert(service.download('alice').log.some(line=>line==='|start'));assert.throws(()=>service.download('bob'),/Finish/);service.cancel('bob');assert.equal(service.status('bob').state,'idle');
    console.log('Owner isolation, CTS player view, queue, primary-job and memory admission gates passed');
  }finally{worker.kill();service.cancel('alice');service.cancel('bob');}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
