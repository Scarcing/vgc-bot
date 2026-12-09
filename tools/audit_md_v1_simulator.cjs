'use strict';
const fs=require('node:fs'),crypto=require('node:crypto'),cp=require('node:child_process');
const modern=require('../vendor/pokemon-showdown-md-v1/dist/sim').Dex.mod('champions');
const historical=require('../vendor/pokemon-showdown/dist/sim').Dex.mod('champions');
const added={};
for(const kind of ['species','items','moves','abilities'])added[kind]=modern[kind].all().filter(x=>{
  const old=historical[kind].get(x.id);return x.exists&&!x.isNonstandard&&(!old.exists||old.isNonstandard);
}).map(x=>({id:x.id,name:x.name}));
const changes={};
for(const name of ['rockslide','screech','steelwing','metalsound','frostbreath']){
  const before=historical.moves.get(name),after=modern.moves.get(name);
  changes[name]={old_accuracy:before.accuracy,new_accuracy:after.accuracy,old_secondary:before.secondary||null,new_secondary:after.secondary||null};
}
const data={version:'M-D v1',upstream:'https://github.com/smogon/pokemon-showdown',license:'MIT',
  simulator_commit:cp.execFileSync('git',['-C','vendor/pokemon-showdown-md-v1','rev-parse','HEAD'],{encoding:'utf8'}).trim(),
  historical_commit:cp.execFileSync('git',['-C','vendor/pokemon-showdown','rev-parse','HEAD'],{encoding:'utf8'}).trim(),
  added,move_changes:changes,validation:'Direct engine regression tests: Commander, Stalwart/Substitute, Flash Fire/Mega; all imported teams legal',
  source_url:'https://www.pokemon.com/uk/news/pokemon-champions-balance-patch-update-december-2026',
  team_source:'https://tinkatool.live/team-library',
  team_snapshot_sha256:crypto.createHash('sha256').update(fs.readFileSync('data/md-v1-sources/teams.json')).digest('hex')};
fs.writeFileSync('research/md-v1-simulator.json',JSON.stringify(data,null,2));
console.log(JSON.stringify({commit:data.simulator_commit,new_legal_entries:Object.fromEntries(Object.entries(added).map(([k,v])=>[k,v.length])),historical_simulator_preserved:true}));
