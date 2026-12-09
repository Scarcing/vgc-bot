'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs');
const {Dex,Battle,Teams,TeamValidator}=require('../vendor/pokemon-showdown-md-v1/dist/sim');
const old=require('../vendor/pokemon-showdown/dist/sim').Dex.mod('champions'),dex=Dex.mod('champions');
const make=(species,ability,moves,item='')=>({species,ability,moves,item,level:50});
function battle(p1,p2){
  const format={...Dex.formats.get('gen9doublescustomgame'),mod:'champions'};
  const b=new Battle({format,formatid:format.id,seed:[1,2,3,4],strictChoices:true});
  b.setPlayer('p1',{team:p1});b.setPlayer('p2',{team:p2});
  b.makeChoices('team 12','team 12');return b;
}
const idle=()=>make('Blissey','Natural Cure',['Splash']);
assert.equal(old.moves.get('rockslide').accuracy,90,'Historical M-C Dex must stay frozen');
assert.equal(dex.moves.get('rockslide').accuracy,95);
assert.equal(dex.moves.get('rockslide').secondary.chance,20);
for(const m of ['screech','steelwing','metalsound','frostbreath'])assert.equal(dex.moves.get(m).accuracy,100,m);
for(const [species,move] of [['emboar','slackoff'],['beedrill','roost'],['hydreigon','roost'],['emolga','tailwind'],['umbreon','wonderroom'],['annihilape','psychup']])assert.ok(dex.species.getLearnsetData(species).learnset[move],`${species} learns ${move}`);
for(const n of ['Heatran','Heatran-Mega','Latias-Mega','Latios-Mega','Dondozo','Tatsugiri-Curly-Mega'])assert.equal(dex.species.get(n).isNonstandard,null,n);
for(const n of ['Heatranite','Latiasite','Latiosite','Tatsugirinite','Choice Band','Choice Specs','Assault Vest','Weakness Policy','Mirror Herb','Flame Orb','Toxic Orb','Adrenaline Orb'])assert.equal(dex.items.get(n).isNonstandard,null,n);
{
  const b=battle([make('Dondozo','Unaware',['Protect']),make('Tatsugiri','Commander',['Protect'])],[idle(),idle()]);
  assert.ok(b.p1.active[1].volatiles.commanding);
  for(const stat of ['atk','def','spa','spd','spe'])assert.equal(b.p1.active[0].boosts[stat],2);
  b.destroy();
}
{
  const b=battle([make('Archaludon','Stalwart',['Flash Cannon']),idle()],[make('Blissey','Natural Cure',['Splash']),idle()]);
  const target=b.p2.active[0];target.addVolatile('substitute');target.volatiles.substitute.hp=100;
  const hp=target.hp;b.makeChoices('move 1 1, move 1','move 1, move 1');
  assert.ok(target.hp<hp,'Updated Stalwart must damage through Substitute');
  assert.equal(target.volatiles.substitute.hp,100);b.destroy();
}
{
  const b=battle([make('Heatran','Flash Fire',['Ancient Power'],'Heatranite'),idle()],[make('Arcanine','Flash Fire',['Ember']),idle()]);
  b.makeChoices('move 1 2, move 1','move 1 1, move 1');
  assert.ok(b.p1.active[0].volatiles.flashfire,'Flash Fire should activate before Mega Evolution');
  b.makeChoices('move 1 2 mega, move 1','move 1 1, move 1');
  assert.equal(b.p1.active[0].species.name,'Heatran-Mega');
  assert.ok(b.p1.active[0].volatiles.flashfire,'Fire boost must persist after Mega Evolution');b.destroy();
}
const corpus=JSON.parse(fs.readFileSync('data/md-v1/corpus.json','utf8')),validator=new TeamValidator(corpus.format);
for(const split of ['train','validation','test'])for(const t of corpus[split])assert.equal(validator.validateTeam(Teams.unpack(t.packed)),null,t.id);
for(const [a,b] of [['train','validation'],['train','test'],['validation','test']])for(const x of corpus[a])for(const y of corpus[b])assert.ok(x.species.filter(s=>y.species.includes(s)).length<5,`${x.id}/${y.id} family leak`);
assert.equal(corpus.train.filter(t=>t.origin==='mc_high_win_rate').length,24);
console.log('M-D balance, new roster/items, Commander, Stalwart, Flash Fire/Mega, team legality and split isolation passed');
