'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),{spawn}=require('node:child_process'),readline=require('node:readline');
const {createService,Battle,EffectTimers,importTeamInput,PublicRoster}=require('../tools/web_battle5.cjs');
const features=require('../tools/live_stage5_features.cjs');
const {normalizeRequest}=require('../tools/serve_stage5.cjs');
const {Teams}=require('../vendor/pokemon-showdown/dist/sim');
const teams=JSON.parse(fs.readFileSync('artifacts/serving-stage5/teams.json'));
async function main(){
  const snow=new EffectTimers();snow.event('|move|p1a: Pelipper|Snowscape');snow.event('|-weather|Snowscape',[{ident:'p1: Pelipper',item:'Sitrus Berry'}]);assert.equal(snow.view()[0].max,5);snow.event('|upkeep');assert.equal(snow.view()[0].min,4);
  snow.event('|-weather|Snowscape|[from] ability: Snow Warning|[of] p1a: Abomasnow',[{ident:'p1: Abomasnow',item:'Icy Rock'}]);assert.equal(snow.view()[0].max,8);
  const roster=new PublicRoster(),names=['Incineroar','Rillaboom','Pelipper','Archaludon','Golisopod','Gholdengo'];
  for(const n of names)roster.event('|poke|p2|'+n+', L50');
  roster.ownRequest({teamPreview:true,side:{pokemon:names.map(n=>({details:n+', L50'}))}});
  roster.ownRequest({side:{pokemon:names.slice(0,4).map(n=>({details:n+', L50',condition:'100/100'}))}});assert.equal(roster.view().p1.filter(p=>p.selected===false).length,2);
  for(const n of names.slice(0,3))roster.event('|switch|p2a: '+n+'|'+n+', L50|100/100');assert.equal(roster.view().p2.filter(p=>p.selected===false).length,0);
  roster.event('|switch|p2a: Archaludon|Archaludon, L50|100/100');assert.equal(roster.view().p2.filter(p=>p.selected===false).length,2);
  const illusion=new PublicRoster();for(const n of ['Zoroark',...names.slice(0,5)])illusion.event('|poke|p2|'+n+', L50');for(const n of names.slice(0,4))illusion.event('|switch|p2a: '+n+'|'+n+', L50|100/100');assert.equal(illusion.view().p2.filter(p=>p.selected===false).length,0);illusion.event('|replace|p2a: Zoroark|Zoroark, L50');assert.equal(illusion.view().p2.filter(p=>p.selected===false).length,2);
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
  fixture.publicEvent('|switch|p1a: Mimikyu|Mimikyu, L50|100/200');fixture.publicEvent('|switch|p2a: Incineroar|Incineroar, L50|100/100');fixture.publicEvent('|-sethp|p1a: Mimikyu|86/200|p2a: Incineroar|43/100');assert.equal(fixture.field.p2[0].condition,'43/100');assert.equal(fixture.field.p1[0].condition,'86/200');fixture.publicEvent('|replace|p2a: Zoroark|Zoroark, L50');assert.equal(fixture.field.p2[0].condition,'43/100');fixture.log=[];
  const revival=Object.assign(Object.create(Battle.prototype),{log:[],preview:{p1:[],p2:[]},field:{p1:[],p2:[]},ownTeam:[{ident:'p1: Salamence',condition:'0 fnt'},{ident:'p1: Incineroar',condition:'70/200'}],state:'playing',lastAction:Date.now()});
  revival.publicEvent('|switch|p1a: Incineroar|Incineroar, L50|70/200');revival.publicEvent('|switch|p1b: Pawmot|Pawmot, L50|160/160');
  revival.publicEvent('|-heal|p1: Salamence|100/200|[from] move: Revival Blessing');assert.equal(revival.field.p1[0].condition,'70/200');assert.equal(revival.field.p1[1].condition,'160/160');assert.equal(revival.ownTeam[0].condition,'100/200');
  revival.publicEvent('|-heal|p1a: Salamence|120/200|[from] move: Revival Blessing');assert.equal(revival.field.p1[0].condition,'70/200');
  revival.publicEvent('|-singleturn|p1a: Incineroar|Protect');assert.equal(revival.field.p1[0].protection,'Protect');revival.publicEvent('|upkeep');assert.equal(revival.field.p1[0].protection,'');
  const revivedRoster=new PublicRoster();revivedRoster.event('|poke|p2|Salamence, L50');revivedRoster.event('|switch|p2a: Salamence|Salamence, L50|100/100');revivedRoster.event('|faint|p2a: Salamence');revivedRoster.event('|switch|p2a: Incineroar|Incineroar, L50|100/100');revivedRoster.event('|-heal|p2: Salamence|50/100|[from] move: Revival Blessing');assert.equal(revivedRoster.view().p2[0].fainted,false);assert.equal(revivedRoster.view().p2[0].condition,'50/100');
  fixture.publicEvent('|-fieldstart|move: Grassy Terrain');fixture.publicEvent('|-fieldstart|move: Trick Room');fixture.publicEvent('|-fieldend|move: Trick Room');
  assert.equal(fixture.terrain,'move: Grassy Terrain');assert.deepEqual(fixture.effects,['move: Grassy Terrain']);
  for(let n=1;n<=700;n++)fixture.publicEvent('|turn|'+n);
  assert.equal(fixture.log.length,703);assert.equal(fixture.view().log.length,600);assert.equal(fixture.view().logStart,103);assert.equal(fixture.view().logTotal,703);
  const worker=spawn(process.env.PYTHON||'python3',['-m','vgc_pipeline.web_policy5'],{stdio:['pipe','pipe','inherit']});
  let adviceInput,adviceCalls=0;
  const infer=msg=>{if(msg.type==='advice'){adviceInput=msg;adviceCalls++;}worker.stdin.write(JSON.stringify(msg)+'\n');};
  let ready=false,resources=false,primary=false;
  const service=createService({teams:teams.slice(0,2),infer,ready:()=>ready,resources:()=>resources,primaryBusy:()=>primary});
  readline.createInterface({input:worker.stdout}).on('line',line=>{const msg=JSON.parse(line);if(msg.type==='ready')ready=true;else service.botChoice(msg);});
  try{
    const until=Date.now()+120000;while(!ready){if(Date.now()>until)throw Error('Policy startup timed out');await new Promise(r=>setTimeout(r,20));}
    const paste=Teams.export(Teams.unpack(teams[0].packed),{useStatPoints:true});
    assert.equal(service.create('alice',paste).state,'queued');assert.equal(service.status('bob').state,'idle');
    assert.throws(()=>service.create('alice',paste),/already/);assert.throws(()=>service.create('invalid','not a team'),/six/);
    resources=true;primary=true;service.tick();assert.equal(service.status('alice').state,'queued');primary=false;service.tick();
    assert.equal(service.status('alice').state,'playing');assert(Number.isInteger(service.status('alice').backgroundSeed));assert(service.status('alice').backgroundSeed>=0&&service.status('alice').backgroundSeed<=0xffffffff);
    for(const owner of ['slot2','slot3','slot4'])assert.equal(service.create(owner,paste).state,'playing');
    assert.equal(service.create('bob',paste).state,'queued');
    assert.throws(()=>service.choose('bob',1,0),/No active/);assert.equal(service.status('bob').request,undefined);
    service.cancel('bob');assert.equal(service.status('bob').state,'idle');
    assert(!('intentions' in service.status('alice')));
    assert.equal(service.setIntentions('alice',true).intentionsEnabled,true);
    assert(!('intentions' in service.status('slot2')));
    assert.throws(()=>service.setIntentions('nobody',true),/Start a battle/);
    assert.throws(()=>service.setIntentions('alice','true'),/valid intentions/);
    assert(!('advice' in service.status('alice')));assert(!('advice' in service.status('slot2')));
    service.setAdvice('alice',true);
    assert.throws(()=>service.setAdvice('nobody',true),/Start a battle/);assert.throws(()=>service.setAdvice('alice','true'),/valid advice/);
    const view=features.createView();let previous=[],decisions=0,intentionDecisions=0,adviceDecisions=0;
    while(Date.now()<until){
      const state=service.status('alice');
      assert(!JSON.stringify(state).includes(teams[1].packed));
      if(state.state==='finished'){console.log('Web battle completed with frozen Stage 5:',decisions,'human decisions');break;}
      const req=state.request;
      if(req&&!req.raw.teamPreview&&(!state.intentions||!state.advice)){await new Promise(r=>setTimeout(r,10));continue;}
      if(state.intentions){
        const info=state.intentions;intentionDecisions++;assert.equal(info.turn,state.turn);assert(info.slots.length>0);
        for(const slot of info.slots)assert(Math.abs(slot.options.reduce((a,o)=>a+o.probability,0)-1)<1e-5);
        assert(!('intentions' in service.setIntentions('alice',false)));
        assert.deepEqual(service.setIntentions('alice',true).intentions,info);
        assert(!('intentions' in service.status('slot2')));
      }
      if(req){
        let overlap=Math.min(previous.length,state.log.length);while(overlap&&!previous.slice(-overlap).every((line,i)=>line===state.log[i]))overlap--;
        for(const line of state.log.slice(overlap))features.update(view,line);previous=state.log.slice();
        assert.equal(req.raw.side.id,'p1');assert([4,6].includes(req.raw.side.pokemon.length));assert(!('p2' in req.raw));
        assert.equal(state.ownTeam.length,req.raw.side.pokemon.length);
        assert(state.ownTeam.every(mon=>mon.types.length&&mon.moves.every(move=>move.name&&move.description)&&Number.isFinite(mon.stats.atk)));
        assert.throws(()=>service.download('bob'),/Finish/);
        if(!req.raw.teamPreview){
          adviceDecisions++;assert.equal(state.advice.requestId,req.id);assert.equal(state.advice.turn,state.turn);
          const expected=features.encode(view,normalizeRequest(req.raw,'p1'));
          assert.deepEqual(adviceInput.observation,expected.observation);assert.deepEqual(adviceInput.actions,expected.actions);
          for(const slot of state.advice.slots)assert(Math.abs(slot.options.reduce((sum,o)=>sum+o.probability,0)-1)<1e-5);
          const before=adviceCalls;assert(!('advice' in service.setAdvice('alice',false)));
          assert.deepEqual(service.setAdvice('alice',true).advice,state.advice);assert.equal(adviceCalls,before,'same request should use cached advice');
          assert(!('advice' in service.status('slot2')));assert(!('index' in state.advice));
        }
        const encoded=features.encode(view,req.raw);const best=encoded.tactical.reduce((best,x,i)=>x.score>encoded.tactical[best].score?i:best,0);
        const index=req.choices.indexOf(encoded.choices[best]);assert(index>=0);
        assert.throws(()=>service.choose('alice',-1,index),/turn changed/);service.choose('alice',req.id,index);assert.equal(service.status('alice').advice,null);decisions++;
        if(decisions>300)throw Error('Battle did not finish');
      }
      await new Promise(r=>setTimeout(r,10));
    }
    assert(adviceDecisions>0);assert(!('advice' in service.download('alice')));
    assert(intentionDecisions>0,'real policy probabilities were never available');assert(!('intentions' in service.download('alice')));
    assert.equal(service.status('alice').state,'finished');assert(service.download('alice').log.some(line=>line==='|start'));assert.equal(service.download('alice').backgroundSeed,service.status('alice').backgroundSeed);assert.throws(()=>service.download('bob'),/Finish/);service.cancel('bob');assert.equal(service.status('bob').state,'idle');
    console.log('Owner isolation, CTS player view, queue, primary-job and memory admission gates passed');
  }finally{service.fail();worker.kill();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
