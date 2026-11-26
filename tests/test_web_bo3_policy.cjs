 'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),{spawn}=require('node:child_process'),readline=require('node:readline');
const {createService}=require('../tools/web_battle5.cjs'),features=require('../tools/live_ots_stage5_features.cjs');
const {Teams}=require('../vendor/pokemon-showdown/dist/sim');
const teams=JSON.parse(fs.readFileSync('artifacts/serving-stage5/teams.json'));
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const worker=spawn(process.env.PYTHON||'python3',['-m','vgc_pipeline.web_policy5'],{stdio:['pipe','pipe','inherit']});let ready=false,calls=0;
  const service=createService({teams:teams.slice(0,3),resources:()=>true,ready:()=>ready,infer:msg=>{if(msg.observation){assert.equal(msg.observation.length,3241);calls++;}worker.stdin.write(JSON.stringify(msg)+'\n');}});
  readline.createInterface({input:worker.stdout}).on('line',line=>{const m=JSON.parse(line);if(m.type==='ready')ready=true;else service.botChoice(m);});
  const deadline=Date.now()+180000;let decisions=0,gameKey,view,known=0,firstSheets;
  try{
    while(!ready){assert(Date.now()<deadline);await pause(10);}
    service.create('tester',Teams.export(Teams.unpack(teams[0].packed),{useStatPoints:true}),true,true,{bestOf:3});
    while(true){
      assert(Date.now()<deadline,'Full BO3 timeout');const s=service.status('tester');
      if(s.series.complete){assert(Math.max(s.series.score.you,s.series.score.opponent)===2);assert([2,3,4,5].includes(s.series.games.length));break;}
      if(s.battleKey!==gameKey){gameKey=s.battleKey;view=features.createView();view.sheet=s.openSheets.p2;known=0;if(firstSheets)assert.deepEqual(s.openSheets,firstSheets);else firstSheets=s.openSheets;}
      const req=s.request;if(req){
        for(const line of s.log.slice(known-(s.logStart||0)))features.update(view,line);known=s.logTotal;
        const encoded=features.encode(view,req.raw),best=encoded.tactical.reduce((a,x,i)=>x.score>encoded.tactical[a].score?i:a,0),index=req.choices.indexOf(encoded.choices[best]);
        assert(index>=0);service.choose('tester',req.id,index,s.battleKey);decisions++;
      }
      await pause(10);
    }
    const end=service.status('tester');for(const g of end.series.games){const archived=service.gameView('tester',g.number);assert.equal(archived.analysis.state,'complete');assert(archived.analysis.turns.length>0);assert(service.download('tester',g.number).log.some(l=>/^\|(win|tie)\b/.test(l)));}
    console.log(JSON.stringify({result:'Frozen Stage 5 OTS BO3 complete',score:end.series.score,games:end.series.games.length,decisions,inferences:calls}));
  }finally{service.fail();worker.kill();}
})().catch(e=>{console.error(e);process.exitCode=1;});
