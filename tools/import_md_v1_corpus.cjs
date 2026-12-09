'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {Dex,Teams,TeamValidator}=require('../vendor/pokemon-showdown-md-v1/dist/sim');
const root=path.resolve(__dirname,'..'),sources=path.join(root,'data/md-v1-sources'),out=path.join(root,'data/md-v1');
const format='gen9championsvgc2026regmd',dex=Dex.mod('champions'),validator=new TeamValidator(format);
const read=p=>JSON.parse(fs.readFileSync(p,'utf8').replace(/^\uFEFF/,''));
const digest=s=>crypto.createHash('sha256').update(s).digest('hex');
const base=s=>dex.species.get(s).baseSpecies;
const id=s=>String(s||'').toLowerCase().replace(/[^a-z0-9]/g,'');
const overlaps=(a,b)=>a.filter(s=>b.includes(s)).length>=5;
const accepted=[],skipped=[],duplicates=[],seen=new Set();
function accept(metadata,sets,origin,raw){
  if(!sets||sets.length!==6)throw Error('Six Pokemon required');
  for(const s of sets){
    const points=Object.values(s.evs||{}),total=points.reduce((a,b)=>a+b,0);
    if(!s.nature||!s.ability||s.moves.length!==4||total<1||total>66||points.some(n=>!Number.isInteger(n)||n<0||n>32))throw Error('Incomplete or incompatible published stat-point spread');
    s.level=50;
  }
  const problems=validator.validateTeam(sets);if(problems)throw Error(problems.join('; '));
  const species=sets.map(s=>base(s.species)).sort(),packed=Teams.pack(sets);
  const canonical=Teams.pack([...sets].map(s=>({...s,name:s.species,moves:[...s.moves].sort()})).sort((a,b)=>a.species.localeCompare(b.species)));
  if(seen.has(canonical)){duplicates.push(metadata.id);return;}
  seen.add(canonical);
  accepted.push({id:metadata.id,title:metadata.title,paste:metadata.paste,species,family:species.join('|'),packed,origin,
    historical_score:metadata.historical_score||null,source_sha256:digest(raw||packed),sets});
}
const library=read(path.join(sources,'teams.json'));
for(const team of library.teams){
  try{
    if(!team.hasEVs)throw Error('No published spreads');
    const hash=team.paste.match(/\/([a-f0-9]{16})\/?$/i)?.[1];
    const paste=read(path.join(sources,'pastes',hash+'.json'));
    if((paste.raw.match(/^(?:EVs|SPs):/gm)||[]).length!==6)throw Error('Missing one or more published spreads');
    accept(team,Teams.import(paste.raw),'md_library',paste.raw);
  }catch(e){skipped.push({id:team.id,origin:'md_library',reason:e.message});}
}
const ranking=read(path.join(sources,'mc-team-ranking.json'));
let selectedMC=0;
for(const row of ranking.ranked){
  if(selectedMC>=24)break;
  try{
    const previous=accepted.length;
    accept({...row.team,historical_score:{games:row.games,wins:row.wins,draws:row.draws,win_score:row.win_score}},Teams.unpack(row.team.packed),'mc_high_win_rate');
    if(accepted.length>previous)selectedMC++;
  }catch(e){skipped.push({id:row.id,origin:'mc_high_win_rate',reason:e.message});}
}
if(selectedMC<8||accepted.filter(t=>t.origin==='md_library').length<30)throw Error('Insufficient coherent legal source teams');
// Connected components prevent five-of-six near-clones from crossing splits.
const parent=accepted.map((_,i)=>i),find=i=>parent[i]===i?i:(parent[i]=find(parent[i]));
for(let i=0;i<accepted.length;i++)for(let j=0;j<i;j++)if(overlaps(accepted[i].species,accepted[j].species))parent[find(i)]=find(j);
const grouped=new Map();accepted.forEach((t,i)=>{const k=find(i);if(!grouped.has(k))grouped.set(k,[]);grouped.get(k).push(t);});
const train=[],validation=[],test=[];
const groups=[...grouped.values()].sort((a,b)=>digest(a.map(t=>t.id).sort().join('|')).localeCompare(digest(b.map(t=>t.id).sort().join('|'))));
const target=Math.max(8,Math.round(accepted.length*.1));
for(const group of groups){
  const split=group.some(t=>t.origin==='mc_high_win_rate')?train:validation.length<target?validation:test.length<target?test:train;
  split.push(...group);
}
if(validation.length<6||test.length<6||train.length<20)throw Error('Insufficient independent split components');
const mdCount=train.filter(t=>t.origin==='md_library').length,mcCount=train.filter(t=>t.origin==='mc_high_win_rate').length;
for(const t of train)t.sampling_weight=(t.origin==='md_library'?.75/mdCount:.25/mcCount);
const data={};
for(const team of train)for(const set of team.sets){
  const s=dex.species.get(set.species).name;
  const record=data[s]||=( {Items:{},Abilities:{},Spreads:{}} );
  const inc=(obj,key)=>obj[key]=(obj[key]||0)+1;
  inc(record.Items,id(set.item)||'nothing');inc(record.Abilities,id(set.ability));
  inc(record.Spreads,set.nature+':'+['hp','atk','def','spa','spd','spe'].map(k=>set.evs[k]||0).join('/'));
}
const clean=rows=>rows.map(({sets,...t})=>t);
const commit=require('node:child_process').execFileSync('git',['-C',path.join(root,'vendor/pokemon-showdown-md-v1'),'rev-parse','HEAD'],{encoding:'utf8'}).trim();
const corpus={format,simulator_commit:commit,source_url:'https://tinkatool.live/team-library',library_updated_at:library.updatedAt,
  split_method:'Seeded family-component split; >=5 shared species never cross splits; selected M-C teams are training only',
  selection_method:ranking.method,training_sampling:{md_library:.75,mc_high_win_rate:.25},
  train:clean(train),validation:clean(validation),test:clean(test),skipped,duplicates};
fs.mkdirSync(out,{recursive:true});
fs.writeFileSync(path.join(out,'corpus.json'),JSON.stringify(corpus,null,2));
fs.writeFileSync(path.join(out,'priors.json'),JSON.stringify({source:'Published training-team spreads only; empirical library prior, not ladder usage',format,data}));
fs.writeFileSync(path.join(out,'import-report.json'),JSON.stringify({published:library.teams.length,accepted_md:accepted.filter(t=>t.origin==='md_library').length,
  selected_mc:selectedMC,splits:{train:train.length,validation:validation.length,test:test.length},train_origins:{md_library:mdCount,mc_high_win_rate:mcCount},
  mc_teams:train.filter(t=>t.origin==='mc_high_win_rate').map(t=>({id:t.id,...t.historical_score})),skipped,duplicates},null,2));
console.log(JSON.stringify({published:library.teams.length,accepted_md:accepted.filter(t=>t.origin==='md_library').length,selected_mc:selectedMC,
  splits:{train:train.length,validation:validation.length,test:test.length},skipped,duplicate_count:duplicates.length},null,2));
