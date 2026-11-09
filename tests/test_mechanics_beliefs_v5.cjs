'use strict';
const assert=require('assert/strict'),fs=require('fs');
const {Dex,Battle}=require('../vendor/pokemon-showdown/dist/sim'),dex=Dex.mod('champions');
const mechanics=require('../tools/mechanics_v5.cjs')(dex),tactics=require('../tools/tactics_v5.cjs')(dex);
function actor(ability,species='Sylveon',item=''){const s=dex.species.get(species);return {ability,species:s,types:s.types,stats:{atk:100,spa:160,spe:100},side:'p1',mon:{item},seen:{volatiles:{}}};}
const m=(move,ability,ctx={},species='Sylveon',item='')=>mechanics.resolve(dex.moves.get(move),actor(ability,species,item),ctx);
for(const [ability,type] of Object.entries({pixilate:'Fairy',aerilate:'Flying',dragonize:'Dragon',refrigerate:'Ice',galvanize:'Electric'})){
 const result=m('hyperbeam',ability);assert.equal(result.type,type);assert(result.basePower>150&&result.basePower<181);
 assert.equal(m('shadowball',ability).type,'Ghost');
}
assert.equal(m('hypervoice','liquidvoice').type,'Water');assert.equal(m('shadowball','normalize').type,'Normal');
assert.equal(m('weatherball','pixilate').type,'Normal','Exception: neutral weather ball must not convert');
assert.equal(m('weatherball','pixilate',{weather:'RainDance'}).type,'Water');assert.equal(m('weatherball','pixilate',{weather:'RainDance'}).basePower,100);
assert.equal(m('weatherball','pixilate',{weather:'Snow'}).type,'Ice');
assert.equal(m('terrainpulse','aerilate',{fields:{grassyterrain:1}}).type,'Grass');
assert.equal(m('terrainpulse','aerilate',{fields:{grassyterrain:1}},'Salamence').type,'Normal');
assert.equal(m('judgment','pixilate',{},'Sylveon','Splash Plate').type,'Water');
assert.equal(m('technoblast','pixilate',{},'Sylveon','Shock Drive').type,'Electric');
assert.equal(m('multiattack','pixilate',{},'Sylveon','Fairy Memory').type,'Fairy');
assert.equal(m('hyperbeam','pixilate',{slots:{p2a:{ability:'neutralizinggas',condition:'100/100'}}}).type,'Normal');
assert.equal(m('hyperbeam','pixilate',{slots:{p2a:{ability:'neutralizinggas',condition:'0 fnt'}}}).type,'Fairy');
assert.equal(m('terrainpulse','aerilate',{fields:{grassyterrain:1,gravity:1}},'Salamence').type,'Grass');
assert.equal(m('revelationdance','pixilate',{},'Oricorio').type,'Fire');
const foe={ability:'',types:['Fighting','Ghost'],stats:{def:100,spd:100},hpMax:200,side:'p2'};
assert(tactics.damage(dex.moves.get('hyperbeam'),actor('pixilate'),foe,tactics.initial())>0);
assert.equal(tactics.damage(dex.moves.get('hyperbeam'),actor(''),foe,tactics.initial()),0);
assert.equal(tactics.damage(dex.moves.get('hyperbeam'),actor('dragonize'),{...foe,types:['Fairy']},tactics.initial()),0);
// Independent simulator execution verifies the key Ghost/Pixilate interaction in the actual mod.
const filler={species:'Magikarp',moves:['splash'],level:50};
const battle=new Battle({formatid:'gen9championsvgc2026regmc',seed:[1,2,3,4],p1:{name:'A',team:[{species:'Sylveon',ability:'Pixilate',moves:['hypervoice'],level:50},filler,filler,filler]},p2:{name:'B',team:[{species:'Annihilape',ability:'Defiant',moves:['splash'],level:50},filler,filler,filler]}});
battle.makeChoices('team 1234','team 1234');battle.makeChoices('move 1, move 1','move 1, move 1');
assert(battle.log.some(x=>x.includes('|-supereffective|p2a:')),'Engine confirms Pixilate attack affects Annihilape');
const prior={source:'test public prior',data:{Annihilape:{Items:{nothing:1,choicescarf:1},Abilities:{defiant:1},Spreads:{'Jolly:0/0/0/0/0/32':1}}}};
const beliefs=require('../tools/beliefs_v5.cjs')(dex,prior),ctx=tactics.initial();
assert.equal(beliefs.speed(dex.species.get('Annihilape'),'Jolly:0/0/0/0/0/32'),156);
const evidence={species:'Annihilape',reference:169,foeFirst:true,reversed:false,status:null,boost:0,context:ctx};
const inferred=beliefs.posterior('Annihilape',{},ctx,'p2',[evidence]);assert(inferred.item_probabilities.choicescarf>.99);
const tailwind=tactics.initial();tailwind.sides.p2.tailwind=1;
const tw=beliefs.posterior('Annihilape',{},tailwind,'p2',[{...evidence,context:tailwind}]);assert(Math.abs(tw.item_probabilities.choicescarf-.5)<.01);
const revealed=beliefs.posterior('Annihilape',{item:'leftovers',itemKnown:true},ctx,'p2',[evidence]);assert.equal(revealed.item_probabilities.leftovers,1,'Revealed item overrides a prior/inference');
const tracker=new beliefs.Tracker(),tracked=tactics.initial();
function line(l){tactics.update(tracked,l);tracker.event(l,tracked);}
line('|switch|p1a: Garchomp|Garchomp, L50|100/100');line('|switch|p2a: Annihilape|Annihilape, L50|100/100');line('|turn|1');
const request={side:{id:'p1',pokemon:[{stats:{spe:169},condition:'100/100',ability:'roughskin',item:'lifeorb'}]}};
tracker.snapshot(request,tracked);line('|move|p2a: Annihilape|Drain Punch|p1a: Garchomp');line('|move|p1a: Garchomp|Earthquake|p2a: Annihilape');line('|turn|2');
assert(tracker.snapshot(request,tracked).Annihilape.item_probabilities.choicescarf>.99,'Public order evidence survives the next turn event');
const usage=JSON.parse(fs.readFileSync('data/usage/2026-09/priors.json','utf8'));assert(usage.data.Annihilape.Items.choicescarf>0);
console.log('Passed: type-changing abilities, dynamic moves/exceptions, Champions engine Pixilate parity, speed/scarf evidence, Tailwind ambiguity and revealed-item precedence.');

