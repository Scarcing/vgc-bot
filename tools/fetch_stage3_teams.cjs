'use strict';
const fs=require('fs'),path=require('path');
const root=path.resolve(__dirname,'..'),source=process.argv[2];
if(!source)throw Error('Pass the existing vgc-lab source directory');
const library=JSON.parse(fs.readFileSync(path.join(source,'data/teams.json'),'utf8'));
if(library.format!=='gen9championsvgc2026regmc')throw Error('Wrong format');
const out=path.join(root,'data/stage3-sources');fs.mkdirSync(path.join(out,'pastes'),{recursive:true});
fs.writeFileSync(path.join(out,'teams.json'),JSON.stringify(library));
const usage=JSON.parse(fs.readFileSync(path.join(source,'data/usage.json'),'utf8'));
fs.writeFileSync(path.join(out,'usage.json'),JSON.stringify({...usage,pokemon:usage.pokemon.map(({name,usage,rank})=>({name,usage,rank}))}));
const candidates=[...new Set(library.teams.filter(t=>t.hasEVs).map(t=>t.paste).filter(u=>/^https:\/\/pokepast\.es\/[a-f0-9]{16}\/?$/i.test(u)))];
let next=0,done=0,fetched=0,cached=0,failed=[];
function progress(){fs.writeFileSync(path.join(out,'progress.json'),JSON.stringify({state:done===candidates.length?'complete':'fetching',done,total:candidates.length,fetched,cached,failed,updated_at:new Date().toISOString()},null,2));}
async function worker(){
  while(next<candidates.length){
    const url=candidates[next++],hash=new URL(url).pathname.replaceAll('/',''),target=path.join(out,'pastes',hash+'.json');
    const local=path.join(source,'data/pastes',hash+'.json');
    if(fs.existsSync(target)){cached++;done++;progress();continue;}
    if(fs.existsSync(local)){fs.copyFileSync(local,target);cached++;done++;progress();continue;}
    try{
      let response;
      for(let attempt=0;attempt<3;attempt++){
        response=await fetch(url.replace(/\/$/,'')+'/json',{signal:AbortSignal.timeout(25000),redirect:'error'});
        if(response.status!==429&&response.status<500)break;
        const seconds=Math.min(120,Math.max(20,Number(response.headers.get('retry-after'))||20));
        await new Promise(r=>setTimeout(r,seconds*1000));
      }
      if(!response.ok)throw Error('HTTP '+response.status);
      const payload=await response.json();if(typeof payload.paste!=='string')throw Error('No paste');
      const result={title:payload.title||'',author:payload.author||'',notes:payload.notes||'',raw:payload.paste,url,fetchedAt:new Date().toISOString()};
      fs.writeFileSync(target,JSON.stringify(result));fetched++;
    }catch(e){failed.push({url,error:e.message});}
    done++;progress();if(done%20===0)console.log(`Team exports ${done}/${candidates.length}; downloaded ${fetched}; cached ${cached}; failed ${failed.length}`);
    await new Promise(r=>setTimeout(r,1000));
  }
}
(async()=>{progress();await Promise.all([worker(),worker()]);progress();console.log(`Finished ${done} exports; ${failed.length} unavailable`);})().catch(e=>{console.error(e.message);process.exitCode=1;});
