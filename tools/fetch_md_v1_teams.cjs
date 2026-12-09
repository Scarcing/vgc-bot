'use strict';
// Read the published library, not account/private team storage.
const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'..'),out=path.join(root,'data/md-v1-sources');
const library=JSON.parse(fs.readFileSync(path.join(out,'teams.json'),'utf8'));
if(library.format!=='gen9championsvgc2026regmd'||!library.teams.length)throw Error('No published M-D teams');
fs.mkdirSync(path.join(out,'pastes'),{recursive:true});
let next=0,done=0;const errors=[];
function progress(){fs.writeFileSync(path.join(out,'fetch-progress.json'),JSON.stringify({done,total:library.teams.length,errors,updated_at:new Date().toISOString()},null,2));}
async function worker(){
  while(next<library.teams.length){
    const team=library.teams[next++],hash=team.paste.match(/^https:\/\/pokepast\.es\/([a-f0-9]{16})\/?$/i)?.[1];
    try{
      if(!hash)throw Error('Unexpected paste URL');
      const target=path.join(out,'pastes',hash+'.json');
      if(!fs.existsSync(target)){
        let payload;
        const local=path.join(root,'../vgc-lab/data/pastes',hash+'.json');
        if(fs.existsSync(local))payload=JSON.parse(fs.readFileSync(local,'utf8'));
        else{
          const url='https://tinkatool.live/api/team?id='+encodeURIComponent(team.id)+'&regulation='+library.format;
          const reply=await fetch(url,{signal:AbortSignal.timeout(30000),redirect:'error'});
          if(!reply.ok)throw Error('Public export HTTP '+reply.status);
          payload={...await reply.json(),source_url:url,downloaded_at:new Date().toISOString()};
        }
        if(typeof payload.raw!=='string')throw Error('Missing published export');
        fs.writeFileSync(target,JSON.stringify(payload));
      }
    }catch(error){errors.push({id:team.id,reason:error.message});}
    done++;progress();
    if(done%25===0)console.log(`Published M-D exports ${done}/${library.teams.length}; unavailable ${errors.length}`);
    await new Promise(resolve=>setTimeout(resolve,250));
  }
}
(async()=>{progress();await Promise.all([worker(),worker(),worker()]);console.log(JSON.stringify({done,errors}));})().catch(e=>{console.error(e);process.exitCode=1;});
