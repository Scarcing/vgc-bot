'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {Dex,Teams,TeamValidator}=require('../vendor/pokemon-showdown-md-v1/dist/sim');
const dex=Dex.mod('champions'),format='gen9championsvgc2026regmd',validator=new TeamValidator(format);
const root=path.resolve(__dirname,'..'),source=path.join(root,'data/team-library/world-cup-reg-m-d');
const destination=path.join(root,'data/md-v1-worldcup-20261209');
if(fs.existsSync(destination)){
  const run=path.join(root,'artifacts/md-v1-cts-worldcup-20261209');
  if(!process.argv.includes('--refresh-prepared')||fs.existsSync(path.join(run,'latest.json'))||JSON.parse(fs.readFileSync(path.join(run,'control.json'),'utf8')).action!=='pause')throw Error('Dataset revision exists; only an untrained, paused preparation may be refreshed explicitly');
  for(const name of ['corpus.json','priors.json','split-report.json']){
    const backup=path.join(run,'preflight-original-'+name);if(!fs.existsSync(backup))fs.copyFileSync(path.join(destination,name),backup);
  }
}
const read=p=>JSON.parse(fs.readFileSync(p,'utf8').replace(/^\uFEFF/,''));
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const index=read(path.join(source,'index.json')),old=read(path.join(root,'data/md-v1/corpus.json'));
const previous=['train','validation','test'].flatMap(s=>old[s]);
const mcReferences=['data/curated-stage3/corpus.json','data/curated/corpus.json','artifacts/pipeline/corpus.json','artifacts/stage2/corpus.json'];
const mcTraining=mcReferences.filter(p=>fs.existsSync(path.join(root,p))).flatMap(p=>read(path.join(root,p)).train||[])
  .map(t=>({...t,species:t.species||Teams.unpack(t.packed).map(m=>dex.species.get(m.species).baseSpecies)}));
const overlap=(a,b)=>a.filter(x=>b.includes(x)).length;
const teams=index.teams.map(entry=>{
  const file=path.resolve(source,entry.file);if(!file.startsWith(source+path.sep))throw Error('Source path escapes library');
  const bytes=fs.readFileSync(file);if(hash(bytes)!==entry.sha256)throw Error('Source hash mismatch '+entry.id);
  const record=JSON.parse(bytes),sets=structuredClone(record.pokemon),problems=validator.validateTeam(sets);
  if(problems)throw Error(entry.id+': '+problems.join('; '));
  const species=sets.map(m=>dex.species.get(m.species).baseSpecies).sort();
  return {id:record.id,title:record.title,species,family:species.join('|'),packed:Teams.pack(sets),
    origin:'world_cup',source_file:path.relative(root,file).replaceAll('\\','/'),source_sha256:entry.sha256,
    generated_spreads:true,sets};
});
const parent=teams.map((_,i)=>i),find=i=>parent[i]===i?i:(parent[i]=find(parent[i]));
for(let i=0;i<teams.length;i++)for(let j=0;j<i;j++)if(overlap(teams[i].species,teams[j].species)>=5)parent[find(i)]=find(j);
const grouped=new Map();teams.forEach((t,i)=>{const k=find(i);if(!grouped.has(k))grouped.set(k,[]);grouped.get(k).push(t);});
const independent=[],forced=[];
for(const group of grouped.values())(group.some(t=>previous.some(o=>overlap(t.species,o.species)>=5))?forced:independent).push(group);
const tags=t=>new Set([...t.species.map(s=>'species:'+s),...t.sets.flatMap(s=>{
  const result=[],ability=dex.abilities.get(s.ability).id,moves=s.moves.map(m=>dex.moves.get(m).id);
  for(const m of ['tailwind','trickroom','fakeout','followme','ragepowder'])if(moves.includes(m))result.push('role:'+m);
  if(['commander','drought','drizzle','sandstream','snowwarning'].includes(ability))result.push('ability:'+ability);
  if(dex.items.get(s.item).megaStone)result.push('mega:'+dex.species.get(s.species).baseSpecies);
  return result;
})]);
const frequencies={};for(const t of independent.flat())for(const tag of tags(t))frequencies[tag]=(frequencies[tag]||0)+1;
const target={train:12,validation:40,test:80},selected={train:[],validation:[],test:[]},counts={train:{},validation:{},test:{}};
// Large groups first, then a recorded deterministic ordering; remaining singleton
// groups permit exact sizes. Score assignments by coverage of the independent pool.
independent.sort((a,b)=>b.length-a.length||hash('20261209:'+a.map(t=>t.id).sort()).localeCompare(hash('20261209:'+b.map(t=>t.id).sort())));
const finalTestEligible=g=>!g.some(t=>mcTraining.some(o=>overlap(t.species,o.species)>=5));
if(independent.filter(finalTestEligible).flat().length<80)throw Error('Not enough pretraining-independent final-test candidates');
for(let gi=0;gi<independent.length;gi++){
  const group=independent[gi];
  const groupCounts={};for(const t of group)for(const tag of tags(t))groupCounts[tag]=(groupCounts[tag]||0)+1;
  const cleanAfter=independent.slice(gi+1).filter(finalTestEligible).flat().length;
  const choices=Object.keys(target).filter(s=>selected[s].length+group.length<=target[s]&&
    (s!=='test'||finalTestEligible(group))&&
    (s==='test'||!finalTestEligible(group)||cleanAfter>=target.test-selected.test.length));
  if(!choices.length)throw Error('Cannot fit family group into exact split targets');
  const cost=s=>Object.entries(groupCounts).reduce((score,[tag,n])=>{
    const desired=frequencies[tag]*target[s]/132,before=counts[s][tag]||0;
    return score+((before+n-desired)**2-(before-desired)**2)/Math.max(1,desired);
  },0);
  choices.sort((a,b)=>cost(a)-cost(b)||(selected[a].length/target[a]-selected[b].length/target[b]));
  const split=choices[0];selected[split].push(...group);
  for(const [tag,n] of Object.entries(groupCounts))counts[split][tag]=(counts[split][tag]||0)+n;
}
selected.train.push(...forced.flat());
if(selected.train.length!==291||selected.validation.length!==40||selected.test.length!==80)throw Error('Unexpected split sizes');
const priorTraining=old.train.map(t=>({...t}));
const train=[...selected.train,...priorTraining];
const mix={world_cup:.5,md_library:.35,mc_high_win_rate:.15};
for(const [origin,weight] of Object.entries(mix)){
  const rows=train.filter(t=>t.origin===origin);if(!rows.length)throw Error('Missing training origin '+origin);
  for(const t of rows)t.sampling_weight=weight/rows.length;
}
const clean=t=>{const {sets,...record}=t;return record;};
const corpus={format,simulator_commit:old.simulator_commit,revision:'world-cup-20261209',
  source_index:'data/team-library/world-cup-reg-m-d/index.json',source_index_sha256:hash(fs.readFileSync(path.join(source,'index.json'))),
  split_seed:20261209,split_method:'Whole >=5-shared-species connected groups; validation/test independent of every original M-D v1 corpus split; final test also independent of known earlier M-C training families',
  old_holdouts:'Retired for new-run strength claims; retained intact in historical corpus',training_sampling:mix,
  train:train.map(clean),validation:selected.validation.map(clean),test:selected.test.map(clean)};
for(const [a,b] of [['train','validation'],['train','test'],['validation','test']])for(const x of corpus[a])for(const y of corpus[b])if(overlap(x.species,y.species)>=5)throw Error('Split family overlap '+x.id+'/'+y.id);
const priors={};
for(const t of train)for(const m of (t.sets||Teams.unpack(t.packed))){
  const name=dex.species.get(m.species).name,record=priors[name]||={Items:{},Abilities:{},Spreads:{}};
  const inc=(obj,key)=>obj[key]=(obj[key]||0)+1;
  inc(record.Items,dex.items.get(m.item).id||'nothing');inc(record.Abilities,dex.abilities.get(m.ability).id);
  inc(record.Spreads,m.nature+':'+['hp','atk','def','spa','spd','spe'].map(k=>m.evs[k]||0).join('/'));
}
fs.mkdirSync(destination,{recursive:true});
fs.writeFileSync(path.join(destination,'corpus.json'),JSON.stringify(corpus,null,2));
fs.writeFileSync(path.join(destination,'priors.json'),JSON.stringify({source:'Training-only published and generated World Cup team spreads; not measured ladder usage',format,data:priors}));
const report={revision:corpus.revision,source_teams:teams.length,family_groups:grouped.size,independent_source_teams:independent.flat().length,
  world_cup_split:Object.fromEntries(Object.entries(selected).map(([s,rows])=>[s,rows.length])),
  combined_split:{train:corpus.train.length,validation:40,test:80},training_origins:Object.fromEntries(Object.keys(mix).map(o=>[o,train.filter(t=>t.origin===o).length])),
  training_sampling:mix,holdout_stats_not_used_in_priors:true,final_test_used_for_checkpoint_selection:false,
  final_test_mc_pretraining_overlap:0,mc_pretraining_references:mcReferences,
  validation_tags:counts.validation,test_tags:counts.test,generated_spreads:'Fixed audited draws for this continuation; not claimed player-confirmed',old_holdouts:corpus.old_holdouts};
fs.writeFileSync(path.join(destination,'split-report.json'),JSON.stringify(report,null,2));
console.log(JSON.stringify({world_cup_split:report.world_cup_split,combined_split:report.combined_split,training_origins:report.training_origins,training_sampling:mix}));
