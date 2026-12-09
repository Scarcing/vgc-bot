'use strict';
// Version-five corrected mechanics sidecar. Approximate damage, not an exact calculator.
// Public-history state and approximate tactical priors, never simulator-private state.
module.exports=function(dex){
  const mechanics=require('./mechanics_v5.cjs')(dex);
  const id=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,''), clip=(x,n=1)=>Math.max(-4,Math.min(4,(Number(x)||0)/n));
  const fraction=c=>{const m=String(c||'').match(/^(\d+)(?:\/(\d+))?/);return m?Number(m[1])/Number(m[2]||100):1;};
  const statuses=['brn','par','slp','psn','tox','frz'],stats=['atk','def','spa','spd','spe','accuracy','evasion'];
  const initial=()=>({turn:0,slots:{},mons:{},sides:{p1:{},p2:{}},fields:{},weather:'none'});
  function update(ctx,line){
    const p=line.split('|'),kind=p[1],ident=p[2]||'',slot=ident.slice(0,3),s=ctx.slots[slot];
    if(kind==='turn')ctx.turn=Number(ident);
    if(['switch','drag','replace'].includes(kind)){
      if(s&&ctx.mons[s.key])ctx.mons[s.key].active=false;
      const key=slot.slice(0,2)+':'+ident.slice(5);
      const previous=ctx.mons[key]||{};
      ctx.slots[slot]={key,ident,details:p[3],condition:p[4],boosts:{},volatiles:{},entered:ctx.turn,lastMove:null,ability:previous.ability||null};
      ctx.mons[key]={...previous,side:slot.slice(0,2),details:p[3],condition:p[4],active:true,moves:previous.moves||[]};
    }
    const current=ctx.slots[slot];
    if(current){
      const mon=ctx.mons[current.key];
      if(['-damage','-heal','-sethp'].includes(kind)){current.condition=p[3];mon.condition=p[3];}
      if(kind==='faint'){current.condition='0 fnt';mon.condition='0 fnt';mon.active=false;}
      if(['detailschange','-formechange'].includes(kind)){current.details=p[3];mon.details=p[3];}
      if(kind==='-status'){current.status=p[3];mon.status=p[3];}
      if(kind==='-curestatus'){current.status=null;mon.status=null;}
      if(kind==='-ability'){current.ability=id(p[3]);mon.ability=current.ability;}
      if(kind==='-item'){current.item=id(p[3]);mon.item=current.item;}
      if(kind==='-enditem'){current.item=null;mon.item=null;}
      if(kind==='move'){current.lastMove=id(p[3]);current.lastMoveTurn=ctx.turn;if(!mon.moves.includes(current.lastMove))mon.moves.push(current.lastMove);}
      if(['-boost','-unboost'].includes(kind))current.boosts[p[3]]=Math.max(-6,Math.min(6,(current.boosts[p[3]]||0)+(kind==='-boost'?1:-1)*Number(p[4])));
      if(kind==='-setboost')current.boosts[p[3]]=Number(p[4]);
      if(['-clearboost','-clearnegativeboost'].includes(kind))for(const k of Object.keys(current.boosts))if(kind==='-clearboost'||current.boosts[k]<0)current.boosts[k]=0;
      if(kind==='-start')current.volatiles[id(p[3].replace(/^move: /,''))]=true;
      if(kind==='-start'&&p[3]==='typechange')current.typeOverride=p[4].split('/');
      if(kind==='-start'&&p[3]==='typeadd')current.typeAddition=p[4];
      if(kind==='-end'&&p[3]==='typechange')delete current.typeOverride;
      if(kind==='-end')delete current.volatiles[id(p[3].replace(/^move: /,''))];
    }
    if(kind==='-clearallboost')for(const v of Object.values(ctx.slots))v.boosts={};
    if(kind==='-weather')ctx.weather=ident;
    if(['-sidestart','-sideend'].includes(kind)){
      const side=ident.slice(0,2),effect=id((p[3]||'').replace(/^move: /,''));
      if(ctx.sides[side]){if(kind==='-sidestart')ctx.sides[side][effect]=ctx.turn;else delete ctx.sides[side][effect];}
    }
    if(['-fieldstart','-fieldend'].includes(kind)){
      const field=id(ident.replace(/^move: /,''));if(kind==='-fieldstart')ctx.fields[field]=ctx.turn;else delete ctx.fields[field];
    }
  }
  const stage=n=>n>=0?(2+n)/2:2/(2-n);
  function entity(mon,ctx,slot,own=true,mega=false){
    if(!mon)return null;
    const seen=ctx.slots[slot],species=dex.species.get((mon.details||seen?.details||'').split(',')[0]);
    if(!species.exists)return null;
    let form=species,ability=id(own?(mon.ability||mon.baseAbility):seen?.ability);
    if(own&&mega){
      const stone=dex.items.get(mon.item),megaName=typeof stone.megaStone==='string'?stone.megaStone:stone.megaStone?.[species.name]||stone.megaStone?.[species.baseSpecies];
      if(megaName){const candidate=dex.species.get(megaName);if(candidate.exists){form=candidate;ability=id(form.abilities?.[0]);}}
    }
    if(!own&&!ability&&new Set(Object.values(form.abilities||{})).size===1)ability=id(Object.values(form.abilities)[0]);
    const hpMax=own?Number(String(mon.condition).split('/')[1]?.split(' ')[0])||form.baseStats.hp+91:form.baseStats.hp+91;
    const values={};
    for(const k of stats.slice(0,5)){
      let value=own?(mon.stats?.[k]||species.baseStats[k]+36):form.baseStats[k]+36;
      if(own&&mega&&form!==species)value*= (form.baseStats[k]+20)/(species.baseStats[k]+20);
      values[k]=value*stage(seen?.boosts?.[k]||0);
    }
    const status=String(mon.condition||'').split(' ')[1]||seen?.status;
    const held=id(own?mon.item:(seen?.item??mon.item));
    if(held==='choiceband')values.atk*=1.5;
    if(held==='choicespecs')values.spa*=1.5;
    if(held==='assaultvest')values.spd*=1.5;
    if(status==='brn')values.atk*=.5;
    if(status==='par')values.spe*=.5;
    const side=slot.slice(0,2);
    if('tailwind' in ctx.sides[side])values.spe*=2;
    const belief=!own?ctx.inference?.[species.baseSpecies]:null;
    if(belief?.effective_speed_mean)values.spe=belief.effective_speed_mean;
    if(own&&id(mon.item)==='choicescarf')values.spe=Math.floor(values.spe*1.5);
    return {mon,species:form,types:[...(seen?.typeOverride||form.types),...(seen?.typeAddition?[seen.typeAddition]:[])],ability,hp:fraction(mon.condition),hpMax,stats:values,status,seen,side,
      moves:own?(mon.moves||[]):(ctx.mons[seen?.key]?.moves||[]),known:own};
  }
  function immune(type,e){
    const ability=e.ability;
    return type==='Ground'&&ability==='levitate'||type==='Water'&&['waterabsorb','stormdrain','dryskin'].includes(ability)||
      type==='Electric'&&['voltabsorb','lightningrod','motordrive'].includes(ability)||type==='Fire'&&ability==='flashfire'||type==='Grass'&&ability==='sapsipper';
  }
  function damage(move,attacker,defender,ctx){
    if(attacker&&!move.resolved)move=mechanics.resolve(move,attacker,ctx);
    if(!attacker||!defender||move.category==='Status'||immune(move.type,defender))return 0;
    if(!dex.getImmunity(move.type,defender.types))return 0;
    const physical=move.category==='Physical',power=move.basePower||(move.damage?70:40);
    let modifier=attacker.types.includes(move.type)?1.5:1;
    modifier*=2**dex.getEffectiveness(move.type,defender.types);
    if(ctx.weather==='SunnyDay')modifier*=move.type==='Fire'?1.5:move.type==='Water'?.5:1;
    if(ctx.weather==='RainDance')modifier*=move.type==='Water'?1.5:move.type==='Fire'?.5:1;
    let accuracy=typeof move.accuracy==='number'?move.accuracy/100:1;
    if(attacker.ability==='noguard'||defender.ability==='noguard')accuracy=1;
    const attack=attacker.stats[physical?'atk':'spa'],defense=defender.stats[physical?'def':'spd'];
    if((physical&&'reflect' in ctx.sides[defender.side])||(!physical&&'lightscreen' in ctx.sides[defender.side])||'auroraveil' in ctx.sides[defender.side])modifier*=2/3;
    return Math.min(2,((22*power*attack/Math.max(20,defense)/50+2)*.925*modifier*accuracy)/defender.hpMax);
  }
  function plausibleMoves(foe){
    const known=foe.moves.map(m=>dex.moves.get(m)).filter(m=>m.exists&&m.category!=='Status');
    if(foe.moves.length>=4)return known; // A complete OTS/revealed moveset needs no invented STAB move.
    const category=foe.species.baseStats.atk>foe.species.baseStats.spa?'Physical':'Special';
    // Public species prior, explicitly not the actual unrevealed moves/stat spread.
    return [...known,...foe.types.map(type=>({id:'unknown-stab-prior',type,category,basePower:80,accuracy:100}))];
  }
  function incoming(mon,foes,ctx){return Math.min(2,foes.reduce((n,f)=>n+(f?Math.max(...plausibleMoves(f).map(m=>damage(m,f,mon,ctx)),0)*.55:0),0));}
  function outgoing(mon,foes,ctx){return Math.max(0,...(mon?.moves||[]).map(name=>{const move=dex.moves.get(name);return Math.max(...foes.map(f=>damage(move,mon,f,ctx)),0);}));}
  function build(request,board,ctx){
    const own=request.side.id,foe=own==='p1'?'p2':'p1';
    const ownEntities=request.side.pokemon.map((mon,i)=>entity(mon,ctx,own+(i===0?'a':i===1?'b':`r${i}`),true));
    const foes=['a','b'].map(s=>{const v=ctx.slots[foe+s]||board[foe+s];return v?entity(v,ctx,foe+s,false):null;});
    return {own,foe,ownEntities,foes};
  }
  function monVector(e,foes,ctx){
    if(!e)return Array(24).fill(0);
    const s=e.seen,b=s?.boosts||{},v=s?.volatiles||{};
    const out=[e.hp,incoming(e,foes,ctx),outgoing(e,foes,ctx),clip(e.stats.spe,300),
      ...stats.map(k=>clip(b[k],6)),Number(!!v.encore),Number(!!v.taunt),Number(!!v.disable),
      Number(e.ability==='intimidate'),Number(e.ability==='regenerator'),Number(e.ability==='naturalcure'),
      Number(e.moves.some(m=>dex.moves.get(m).selfSwitch)),Number(e.moves.includes('fakeout')),
      Number(s?.lastMoveTurn===ctx.turn-1),Number(s?.lastMove==='protect'),Number(e.known),Number(!!s),Number(e.hp>0)];
    return out;
  }
  function potential(request,ctx){
    if(request.teamPreview)return 0;
    const own=request.side.id,foe=own==='p1'?'p2':'p1';
    const health=request.side.pokemon.reduce((n,m)=>n+fraction(m.condition),0);
    const knownDamage=Object.values(ctx.mons).filter(m=>m.side===foe).reduce((n,m)=>n+1-fraction(m.condition),0);
    return Math.max(-1,Math.min(1,(health-(4-knownDamage))/4));
  }
  function encode(request,board,ctx,choices){
    const info=build(request,board,ctx),{own,foe,ownEntities,foes}=info;
    const observation=[];
    for(let i=0;i<6;i++)observation.push(...monVector(ownEntities[i],foes,ctx));
    for(const f of foes)observation.push(...monVector(f,ownEntities.slice(0,2),ctx));
    for(const side of [own,foe])for(const effect of ['tailwind','reflect','lightscreen','auroraveil','safeguard','spikes','stealthrock']){
      observation.push(Number(effect in ctx.sides[side]),clip(ctx.turn-(ctx.sides[side][effect]??ctx.turn),5));
    }
    for(const field of ['trickroom','gravity','grassyterrain','electricterrain','psychicterrain','mistyterrain'])observation.push(Number(field in ctx.fields));
    observation.push(potential(request,ctx),Number(!!request.forceSwitch),Number(!!request.teamPreview));
    while(observation.length<320)observation.push(0);
    const actions=[],tactical=[],action_classes=[];
    for(const choice of choices){
      const vector=Array(128).fill(0);
      if(choice.startsWith('team ')){
        [...choice.slice(5)].forEach((n,i)=>monVector(ownEntities[Number(n)-1],foes,ctx).forEach((x,j)=>{vector[i*24+j]=x;}));
        actions.push(vector);tactical.push({score:0,switches:0,pivots:0});action_classes.push(0);continue;
      }
      const parts=choice.split(', ').map(c=>c.split(' '));
      const planned=ownEntities.slice(0,2);
      parts.forEach((p,i)=>{if(p[0]==='switch')planned[i]=ownEntities[Number(p[1])-1];});
      let score=0,switches=0,pivots=0,damageTo=[0,0],selfDamage=0;
      parts.forEach((p,i)=>{
        const offset=i*64,current=ownEntities[i],replacement=planned[i],switching=p[0]==='switch';
        if(!current)return;
        const risk=incoming(current,foes,ctx),nextRisk=incoming(replacement,foes,ctx),power=outgoing(current,foes,ctx),nextPower=outgoing(replacement,foes,ctx);
        let slotScore=0;
        const b=current.seen?.boosts||{},v=current.seen?.volatiles||{};
        const reset=(v.encore?.25:0)+(v.disable?.1:0)+.035*Math.max(0,-(b.atk||0),-(b.spa||0));
        const regen=replacement?.ability==='regenerator'?0:current.ability==='regenerator'?Math.min(.33,1-current.hp):0;
        const intimidate=replacement?.ability==='intimidate'?.10*foes.filter(f=>f&&f.species.baseStats.atk>=f.species.baseStats.spa).length:0;
        if(switching){
          switches++;slotScore=-.45*nextRisk+.25*(nextPower-power)+.20*Math.min(risk,current.hp)+reset+.35*regen+intimidate-.06;
          if(request.forceSwitch)slotScore=.4*nextPower-.5*nextRisk+intimidate;
        }else if(p[0]==='move'){
          const requested=request.active?.[i]?.moves[Number(p[1])-1];if(!requested)return;
          const baseMove=dex.moves.get(requested.id||requested.move),target=Number(p[2])||0;
          const attacker=entity(request.side.pokemon[i],ctx,own+(i?'b':'a'),true,p.includes('mega'));
          const move=mechanics.resolve(baseMove,attacker,ctx);
          let dealt=0,priority=move.priority||0;
          if(move.category!=='Status'){
            let targets=target>0?[target-1]:['allAdjacent','allAdjacentFoes'].includes(requested.target)?[0,1]:[];
            for(const t of targets){const d=damage(move,attacker,foes[t],ctx)*(targets.length>1?.75:1);damageTo[t]+=d;dealt+=Math.min(d,foes[t]?.hp||0);}
            if(target<0){const d=damage(move,attacker,planned[-target-1],ctx);selfDamage+=d;dealt-=1.4*d;}
            if(requested.target==='allAdjacent'&&planned[i^1]){
              const partnerParts=parts[i^1],partnerMove=partnerParts?.[0]==='move'?request.active?.[i^1]?.moves[Number(partnerParts[1])-1]:null;
              const protectedAlly=partnerMove&&['protect','detect','spikyshield','banefulbunker','silktrap','burningbulwark'].includes(id(partnerMove.id||partnerMove.move));
              if(!protectedAlly)selfDamage+=damage(move,attacker,planned[i^1],ctx)*.75;
            }
            const faster=priority>0||foes.every(f=>!f||('trickroom' in ctx.fields?attacker.stats.spe<f.stats.spe:attacker.stats.spe>f.stats.spe));
            slotScore=.75*dealt-.45*risk*(faster?.65:1);
            if(move.self?.volatileStatus==='mustrecharge')slotScore-=.12*Math.max(0,1-dealt);
            if(move.self?.boosts?.spa<0)slotScore-=.025*Math.abs(move.self.boosts.spa);
            if(move.id==='fakeout'&&ctx.turn-(current.seen?.entered??0)<=1)slotScore+=.18;
            if(move.id==='fakeout'&&ctx.turn-(current.seen?.entered??0)>1)slotScore=-.6-.45*risk;
          }else{
            const protective=['protect','detect','spikyshield','banefulbunker','silktrap','burningbulwark'].includes(move.id);
            slotScore=-.35*risk;
            if(protective)slotScore=.18*risk+.06*power-(current.seen?.lastMove===move.id?.7:0);
            if(move.id==='tailwind')slotScore+=('tailwind' in ctx.sides[own]?-.3:.5);
            if(move.id==='trickroom')slotScore+=('trickroom' in ctx.fields?-.2:ownEntities.slice(0,2).every(e=>e&&foes.every(f=>!f||e.stats.spe<f.stats.spe))?.45:-.15);
            if(['reflect','lightscreen','auroraveil'].includes(move.id))slotScore+=move.id in ctx.sides[own]?-.3:.30;
            if(move.heal)slotScore+=Math.min(1-current.hp,Number(move.heal[0])/Number(move.heal[1]))*.6;
            if(move.boosts&&Object.values(move.boosts).some(x=>x>0))slotScore+=.22*(1-Math.min(risk,1));
            if(['ragepowder','followme'].includes(move.id))slotScore+=.2*Math.max(0,incoming(planned[i^1],foes,ctx)-risk);
            if(['encore','taunt'].includes(move.id))slotScore+=.12;
          }
          if(move.selfSwitch){
            pivots++;
            const bench=ownEntities.filter((e,j)=>j>=2&&e?.hp>0);
            const gain=Math.max(0,...bench.map(e=>.25*(outgoing(e,foes,ctx)-power)+.25*(risk-incoming(e,foes,ctx))));
            slotScore+=gain+reset*.6;
          }
          vector[offset+20]=clip(dealt);vector[offset+21]=clip(priority,5);vector[offset+22]=Number(!!move.selfSwitch);
          vector[offset+23]=Number(move.category==='Status');vector[offset+24]=Number(p.includes('mega'));
        }
        const data=[Number(switching),risk,nextRisk,power,nextPower,nextRisk-risk,nextPower-power,current.hp,replacement?.hp||0,
          reset,regen,intimidate,slotScore,Number(!!v.encore),Number(!!v.taunt),clip(current.stats.spe,300),clip(replacement?.stats.spe,300),
          Number('trickroom' in ctx.fields),Number('tailwind' in ctx.sides[own]),Number('tailwind' in ctx.sides[foe])];
        data.forEach((x,j)=>{vector[offset+j]=clip(x);});score+=slotScore;
      });
      score-=.45*selfDamage;
      for(let j=0;j<2;j++)score-=.22*Math.max(0,damageTo[j]-(foes[j]?.hp||0));
      if(switches===2&&!request.forceSwitch)score-=.08;
      vector[125]=clip(selfDamage);vector[126]=clip(score);vector[127]=switches/2;
      if(!vector.every(Number.isFinite)||!Number.isFinite(score))throw Error('Nonfinite tactical features');
      actions.push(vector);tactical.push({score,switches,pivots,selfDamage});
      action_classes.push(request.forceSwitch?0:Math.min(2,switches));
    }
    return {observation:observation.slice(0,320),actions,tactical,action_classes,potential:potential(request,ctx)};
  }
  return {initial,update,encode,potential,damage,build,incoming,outgoing,entity};
};
