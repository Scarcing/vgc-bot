'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs');
const {Teams,TeamValidator,Dex}=require('../vendor/pokemon-showdown-md-v1/dist/sim');
const corpus=JSON.parse(fs.readFileSync('data/md-v1-worldcup-20261209/corpus.json','utf8'));
const priors=JSON.parse(fs.readFileSync('data/md-v1-worldcup-20261209/priors.json','utf8'));
const schedule=JSON.parse(fs.readFileSync('data/md-v1-worldcup-20261209/validation-schedule.json','utf8'));
const validator=new TeamValidator(corpus.format),dex=Dex.mod('champions');
assert.equal(corpus.train.length,446);assert.equal(corpus.validation.length,40);assert.equal(corpus.test.length,80);
assert.equal(corpus.train.filter(t=>t.origin==='world_cup').length,291);
for(const [origin,target] of Object.entries(corpus.training_sampling))assert.ok(Math.abs(corpus.train.filter(t=>t.origin===origin).reduce((n,t)=>n+t.sampling_weight,0)-target)<1e-10);
for(const split of ['train','validation','test'])for(const t of corpus[split])assert.equal(validator.validateTeam(Teams.unpack(t.packed)),null,t.id);
for(const [a,b] of [['train','validation'],['train','test'],['validation','test']])for(const x of corpus[a])for(const y of corpus[b])assert.ok(x.species.filter(s=>y.species.includes(s)).length<5,`${x.id}/${y.id} leakage`);
const original=JSON.parse(fs.readFileSync('data/md-v1/corpus.json','utf8'));
for(const split of ['validation','test'])for(const x of corpus[split])for(const y of ['train','validation','test'].flatMap(k=>original[k]))assert.ok(x.species.filter(s=>y.species.includes(s)).length<5,'Original M-D family leakage');
for(const file of ['data/curated-stage3/corpus.json','data/curated/corpus.json','artifacts/pipeline/corpus.json','artifacts/stage2/corpus.json'])if(fs.existsSync(file))for(const old of JSON.parse(fs.readFileSync(file,'utf8')).train||[]){
 const species=old.species||Teams.unpack(old.packed).map(m=>dex.species.get(m.species).baseSpecies);
 for(const t of corpus.test)assert.ok(t.species.filter(s=>species.includes(s)).length<5,'Earlier M-C pretraining family leakage');
}
// Rebuild the entire prior table from training exports; held-out spread draws
// would alter this table and fail the check.
const expected={};
for(const team of corpus.train)for(const set of Teams.unpack(team.packed)){
  const species=dex.species.get(set.species).name,record=expected[species]||={Items:{},Abilities:{},Spreads:{}};
  const add=(obj,key)=>obj[key]=(obj[key]||0)+1;
  add(record.Items,dex.items.get(set.item).id||'nothing');add(record.Abilities,dex.abilities.get(set.ability).id);
  add(record.Spreads,set.nature+':'+['hp','atk','def','spa','spd','spe'].map(k=>set.evs[k]||0).join('/'));
}
assert.deepEqual(priors.data,expected);
const allowed=new Set(corpus.validation.map(t=>t.id)),slots={};
assert.equal(schedule.split,'validation');assert.equal(schedule.fixtures.length,160);
for(const row of schedule.fixtures)for(const team of row.teams){assert.ok(allowed.has(team));slots[team]=(slots[team]||0)+1;}
assert.equal(Object.keys(slots).length,40);assert.ok(Object.values(slots).every(n=>n===8));
for(let i=0;i<schedule.fixtures.length;i+=4){
 const rows=schedule.fixtures.slice(i,i+4),selected=rows.map(r=>r.teams[r.seat==='p1'?0:1]);
 assert.equal(selected[0],selected[1]);assert.equal(selected[2],selected[3]);
 assert.deepEqual(rows[0].game_seeds,rows[3].game_seeds);
}
console.log('291/40/80 split, 446-team combined pool, 50/35/15 sampling, legality, family isolation, training-only priors and balanced validation schedule passed');
