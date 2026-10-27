'use strict';
// Read-only import from the user's existing analysis project. Never rewrites it.
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const {Teams, TeamValidator, Dex} = require('../vendor/pokemon-showdown/dist/sim');
const root = path.resolve(__dirname,'..'), source = process.argv[2];
if (!source) throw Error('Pass data/stage3-sources');
const read = p => JSON.parse(fs.readFileSync(p,'utf8').replace(/^\uFEFF/,''));
const digest = s => crypto.createHash('sha256').update(s).digest('hex');
const library = read(path.join(source,'teams.json'));
if (library.format !== 'gen9championsvgc2026regmc') throw Error('Wrong library regulation');
const usage = read(path.join(source,'usage.json'));
const dex = Dex.mod('champions'), validator = new TeamValidator(library.format);
const usageMap = new Map(usage.pokemon.map(p => [dex.species.get(p.name).baseSpecies || p.name,p.usage]));
const out = path.join(root,'data/curated-stage3'); fs.mkdirSync(out,{recursive:true});
const accepted=[], rejected=[], missing=[], packs=new Set();
for (const team of library.teams.filter(t => t.hasEVs)) {
  const match = team.paste?.match(/^https:\/\/pokepast\.es\/([a-f0-9]{16})\/?$/i);
  if (!match) { rejected.push({id:team.id,reason:'invalid paste URL'}); continue; }
  const cached = path.join(source,'pastes',match[1]+'.json');
  if (!fs.existsSync(cached)) {missing.push(team.id); continue;}
  const paste = read(cached), sets = Teams.import(paste.raw || '');
  if (!sets || sets.length !== 6 || (paste.raw.match(/^EVs:/gm)||[]).length !== 6) {
    rejected.push({id:team.id,reason:'requires six complete exported spreads'});continue;
  }
  const incomplete = sets.some(s => !s.nature || !s.ability || s.moves.length!==4 || !s.evs ||
    Object.values(s.evs).some(x=>!Number.isInteger(x)||x<0||x>32) ||
    Object.values(s.evs).reduce((a,b)=>a+b,0)<=0 || Object.values(s.evs).reduce((a,b)=>a+b,0)>66);
  if(incomplete){rejected.push({id:team.id,reason:'incomplete or incompatible Champions stat points'});continue;}
  // The format sets level 50; make that default explicit. Never invent missing spreads.
  sets.forEach(s=>{s.level=50;});
  const problems=validator.validateTeam(sets);
  if(problems){rejected.push({id:team.id,reason:problems.join('; ')});continue;}
  const packed=Teams.pack(sets);
  if(packs.has(packed))continue; packs.add(packed);
  const species=sets.map(s=>dex.species.get(s.species).baseSpecies || s.species).sort();
  accepted.push({id:team.id,title:team.title,player:team.player,paste:team.paste,source:team.source,
    event:team.event,rank:team.rank,date:team.date,paste_fetched_at:paste.fetchedAt,
    source_sha256:digest(paste.raw),family:species.join('|'),species,packed,
    export:Teams.export(sets,{useStatPoints:true}),original_export:paste.raw,
    species_usage_score:species.reduce((n,s)=>n+(usageMap.get(s)||0),0)});
}
// Keep near-identical six-Pokemon families (at least 5 shared species) together.
const groups=[];
for(const t of accepted){
  const overlaps=groups.filter(g=>g.some(u=>u.species.filter(s=>t.species.includes(s)).length>=5));
  if(!overlaps.length)groups.push([t]);
  else {const target=overlaps[0];target.push(t);for(const other of overlaps.slice(1)){target.push(...other);groups.splice(groups.indexOf(other),1);}}
}
groups.sort((a,b)=>digest('stage3:'+a.map(t=>t.family).sort().join(';')).localeCompare(digest('stage3:'+b.map(t=>t.family).sort().join(';'))));
const corpus={provenance:'User team library: expanded public M-C tournament teams; six explicit spreads; unmodified stat points; Showdown validator passed',
  source_url:'https://hkvgc-tool.vercel.app/team-library',library_updated_at:library.updatedAt,
  usage_source:usage.url,usage_month:usage.month,usage_cutoff:usage.cutoff,
  popularity_note:'Species usage sum is a coverage proxy, not a measured whole-team usage rate.',
  family_rule:'Connected components of teams sharing at least five base species; no component crosses splits.',
  train:[],validation:[],test:[]};
const old=read(path.join(root,'artifacts/stage2/corpus.json'));
const previouslyUsed=[...old.train,...old.validation,...old.test];
let freshIndex=0;
for(const g of groups){
  const known=g.some(t=>previouslyUsed.some(u=>u.species.filter(s=>t.species.includes(s)).length>=5));
  const index=known?-1:freshIndex++;
  const split=known?'train':index%5===0?'test':index%5===1?'validation':'train';
  corpus[split].push(...g.sort((a,b)=>b.species_usage_score-a.species_usage_score));
}
corpus.holdout_rule='Validation/test components contain no team sharing five base species with any stage-two train/validation/test team. Consumed stage-two holdouts become development/training data.';
corpus.fresh_family_components=freshIndex;
if(corpus.train.length<12||corpus.validation.length<4||corpus.test.length<4)throw Error('Insufficient independent coherent team families');
corpus.simulator_commit=require('child_process').execFileSync('git',['-C',path.join(root,'vendor/pokemon-showdown'),'rev-parse','HEAD'],{encoding:'utf8'}).trim();
fs.writeFileSync(path.join(out,'corpus.json'),JSON.stringify(corpus,null,2));
const benchmark=[...corpus.validation].sort((a,b)=>b.species_usage_score-a.species_usage_score)[0];
fs.writeFileSync(path.join(out,'benchmark-team.txt'),benchmark.export+'\n');
fs.writeFileSync(path.join(out,'benchmark-team.json'),JSON.stringify(benchmark,null,2));
const report={imported_at:new Date().toISOString(),library_teams:library.teams.length,spread_flagged:library.teams.filter(t=>t.hasEVs).length,
  accepted:accepted.length,independent_family_components:groups.length,train:corpus.train.length,validation:corpus.validation.length,test:corpus.test.length,
  cached_only:false,uncached_not_imported:missing.length,rejected,benchmark:{id:benchmark.id,title:benchmark.title,paste:benchmark.paste,spread_file:'data/curated-stage3/benchmark-team.txt'}};
fs.writeFileSync(path.join(out,'import-report.json'),JSON.stringify(report,null,2));
console.log(JSON.stringify(report,null,2));
