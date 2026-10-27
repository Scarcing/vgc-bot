'use strict';
const assert=require('assert');
const {Dex}=require('../vendor/pokemon-showdown/dist/sim');
const features=require('../tools/features_v2.cjs')(Dex.mod('champions'));
const request={side:{id:'p1',pokemon:[{details:'Charizard, L50',condition:'150/150',stats:{spa:150,spe:120}}]},
  active:[{moves:[{id:'heatwave',target:'allAdjacentFoes',pp:16}]}]};
for(const choice of ['move 1','move 1 mega']){
  const action=features.action(choice,request,{});
  assert.equal(action.length,128);
  assert(action.every(Number.isFinite),'Automatic-target Mega choice must have finite features');
}
console.log('Structured feature tests passed');
