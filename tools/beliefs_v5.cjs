'use strict';
// Approximate factorized public-data posterior. No enemy request, private set or RNG input.
module.exports=function(dex,priors){
  const id=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
  const stage=n=>n>=0?(2+n)/2:2/(2-n);
  const top=(obj,n)=>Object.entries(obj||{}).filter(([,v])=>Number(v)>0).sort((a,b)=>b[1]-a[1]).slice(0,n);
  function speed(species,spread){
    const [nature,points]=spread.split(':'),values=points?.split('/').map(Number);
    if(values?.length!==6||values.some(v=>v<0||v>32)||values.reduce((a,b)=>a+b,0)>66)return null;
    const n=dex.natures.get(nature);let result=species.baseStats.spe+values[5]+20;
    if(n.plus==='spe')result=Math.floor(result*1.1);if(n.minus==='spe')result=Math.floor(result*.9);
    return result;
  }
  function effective(raw,item,ability,status,boost,side,ctx){
    let result=raw*stage(boost||0);
    if(item==='choicescarf')result*=1.5;
    if(['ironball','machobrace','poweranklet','powerband','powerbelt','powerbracer','powerlens','powerweight'].includes(item))result*=.5;
    if(status==='par'&&ability!=='quickfeet')result*=.5;
    if(ability==='quickfeet'&&status)result*=1.5;
    if('tailwind' in ctx.sides[side])result*=2;
    const weather=id(ctx.weather);
    if((ability==='swiftswim'&&['raindance','primordialsea'].includes(weather))||
       (ability==='chlorophyll'&&['sunnyday','desolateland'].includes(weather))||
       (ability==='sandrush'&&weather==='sandstorm')||
       (ability==='slushrush'&&['snow','snowscape','hail'].includes(weather))||
       (ability==='surgesurfer'&&'electricterrain' in ctx.fields))result*=2;
    if(ability==='unburden')return null; // Activation cannot be assumed from species alone.
    return Math.floor(result);
  }
  function posterior(speciesName,seen,ctx,side,constraints=[]){
    const species=dex.species.get(speciesName),record=priors.data[species.name]||priors.data[species.baseSpecies]||{};
    let items=seen.itemKnown?[[seen.item||'nothing',1]]:top(record.Items,16);
    if(!items.length)items=[['nothing',1],['choicescarf',.1]];
    if(!seen.itemKnown&&!items.some(([x])=>x==='choicescarf'))items.push(['choicescarf',.0001]);
    let abilities=seen.ability?[[seen.ability,1]]:top(record.Abilities,4);
    if(!abilities.length)abilities=Object.values(species.abilities).map(x=>[id(x),1]);
    let spreads=top(record.Spreads,48);
    if(!spreads.length)spreads=[['Jolly:0/0/0/0/0/32',1],['Serious:0/0/0/0/0/0',1]];
    const candidates=[];
    for(const [spread,sw] of spreads){const raw=speed(species,spread);if(raw===null)continue;
      for(const [item,iw] of items)for(const [ability,aw] of abilities){
        const current=effective(raw,item,ability,seen.status,seen.boosts?.spe,side,ctx);if(current===null)continue;
        let weight=sw*iw*aw;
        for(const c of constraints){
          if(id(c.species)!==id(species.name))continue;
          const value=effective(raw,item,ability,c.status,c.boost,side,c.context);if(value===null)continue;
          // Ties can resolve either way. Soft likelihood leaves room for unmodelled effects.
          const consistent=c.reversed?(c.foeFirst?value<=c.reference:value>=c.reference):(c.foeFirst?value>=c.reference:value<=c.reference);
          if(!consistent)weight*=.001;
        }
        candidates.push({item,ability,spread,raw,current,weight});
      }
    }
    const sum=candidates.reduce((n,c)=>n+c.weight,0);if(!sum)return null;
    const itemsOut={},abilitiesOut={};let mean=0,min=Infinity,max=0;
    for(const c of candidates){const p=c.weight/sum;itemsOut[c.item]=(itemsOut[c.item]||0)+p;abilitiesOut[c.ability]=(abilitiesOut[c.ability]||0)+p;mean+=c.current*p;if(p>.0001){min=Math.min(min,c.current);max=Math.max(max,c.current);}}
    return {species:species.name,effective_speed_mean:mean,effective_speed_range:[min,max],item_probabilities:itemsOut,
      ability_probabilities:abilitiesOut,observations:constraints.length,source:priors.source,
      semantics:'Approximate factorized item/ability/spread prior with public order evidence; not proof of an unrevealed item'};
  }
  class Tracker{
    constructor(){this.turnMoves=[];this.dirty=false;this.constraints={};this.seen={};this.request=null;}
    event(line,ctx){
      const p=line.split('|'),kind=p[1],slot=(p[2]||'').slice(0,3);
      if(kind==='turn'){this.completedMoves=this.turnMoves;this.completedDirty=this.dirty;this.turnMoves=[];this.dirty=false;}
      if(['switch','drag','replace','detailschange','-formechange','-mega','-weather','-fieldstart','-fieldend','-sidestart','-sideend','-activate','cant'].includes(kind))this.dirty=true;
      if(['-boost','-unboost','-setboost'].includes(kind)&&p[3]==='spe')this.dirty=true;
      if(['-status','-curestatus','-start','-end','-item','-enditem'].includes(kind))this.dirty=true;
      const current=ctx.slots[slot];
      if(current){
        const key=current.key,prior=this.seen[key]||{};
        if(kind==='-item')this.seen[key]={...prior,item:id(p[3]),itemKnown:true};
        if(kind==='-enditem')this.seen[key]={...prior,item:null,itemKnown:true};
      }
      if(kind==='move'&&['quash','afteryou','instruct'].includes(dex.moves.get(p[3]).id))this.dirty=true;
      if(kind==='move'&&!line.includes('[still]'))this.turnMoves.push({slot,move:dex.moves.get(p[3]),order:this.turnMoves.length});
    }
    snapshot(request,ctx){
      const side=request.side.id,enemy=side==='p1'?'p2':'p1';
      const moves=this.completedMoves||[];
      if(this.request&&!this.completedDirty&&!request.teamPreview&&!request.forceSwitch){
        for(const own of moves.filter(m=>m.slot.startsWith(side)))for(const foe of moves.filter(m=>m.slot.startsWith(enemy))){
          const ownMon=this.request.side.pokemon[own.slot.endsWith('a')?0:1],slot=ctx.slots[foe.slot];
          if(!ownMon||!slot||own.move.priority!==foe.move.priority||own.move.onModifyPriority||foe.move.onModifyPriority)continue;
          const species=dex.species.get(slot.details.split(',')[0]);
          const possible=Object.values(species.abilities).map(id);
          if(possible.some(a=>['prankster','triage','galewings','quickdraw','stall'].includes(a)))continue;
          if(['afteryou','quash','instruct','dancer'].includes(own.move.id)||['afteryou','quash','instruct'].includes(foe.move.id))continue;
          const ownAbility=id(ownMon.ability||ownMon.baseAbility);
          if(['prankster','triage','galewings','quickdraw','stall'].includes(ownAbility)||['laggingtail','fullincense','quickclaw','custapberry'].includes(id(ownMon.item)))continue;
          const ownSlot=ctx.slots[own.slot],status=String(ownMon.condition).split(' ')[1]||ownSlot?.status;
          const reference=effective(ownMon.stats.spe,id(ownMon.item),ownAbility,status,ownSlot?.boosts?.spe,side,ctx);
          if(reference===null)continue;
          const key=slot.key;
          (this.constraints[key]||=[]).push({species:species.name,reference,foeFirst:foe.order<own.order,reversed:'trickroom' in ctx.fields,
            status:slot.status,boost:slot.boosts.spe||0,context:JSON.parse(JSON.stringify({weather:ctx.weather,fields:ctx.fields,sides:ctx.sides}))});
          this.constraints[key]=this.constraints[key].slice(-8);
        }
      }
      this.completedMoves=null;this.completedDirty=true;this.request=structuredClone(request);
      const output={};
      for(const slot of Object.values(ctx.slots).filter(s=>s.ident.startsWith(enemy))){
        const species=dex.species.get(slot.details.split(',')[0]);
        const seen={...slot,...this.seen[slot.key]};
        if(slot.item&&!seen.itemKnown)Object.assign(seen,{item:slot.item,itemKnown:true});
        const value=posterior(species.name,seen,ctx,enemy,this.constraints[slot.key]||[]);
        if(value)output[species.baseSpecies]=value;
      }
      ctx.inference=output;return output;
    }
  }
  return {Tracker,posterior,effective,speed};
};
