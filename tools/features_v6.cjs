'use strict';
// Actor inputs contain only its own request and public history/dex data.
module.exports=function(dex){
  const preview=require('./preview_v5.cjs')(dex),tactics=require('./tactics_train5.cjs')(dex);
  const mechanics=require('./mechanics_v5.cjs')(dex);
  const types=['Normal','Fire','Water','Electric','Grass','Ice','Fighting','Poison','Ground','Flying','Psychic','Bug','Rock','Ghost','Dragon','Dark','Steel','Fairy'];
  const abilities=['intimidate','competitive','defiant','stamina','grassysurge','lightningrod','levitate','regenerator','stormdrain','waterabsorb','drought','drizzle','sandstream','noguard','pixilate','aerilate','dragonize','refrigerate','galvanize','normalize','liquidvoice'];
  const id=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
  const hp=c=>{const m=String(c||'').match(/^(\d+)(?:\/(\d+))?/);return m?Number(m[1])/Number(m[2]||100):1;};
  function token(mon,species,own,seen,active,ctx){
    if(!species?.exists)return Array(168).fill(0);
    const ability=id(own?(mon.ability||mon.baseAbility):seen?.ability);
    const v=[...types.map(t=>Number(species.types.includes(t))),...['hp','atk','def','spa','spd','spe'].map(k=>species.baseStats[k]/200),
      ...['atk','def','spa','spd','spe'].map(k=>own?(mon.stats?.[k]||0)/300:0),hp(mon.condition),Number(active),Number(own),Number(!!seen),
      ...['brn','par','slp','psn','tox','frz'].map(s=>Number(String(mon.condition||'').split(' ').includes(s)||seen?.status===s)),
      ...['atk','def','spa','spd','spe','accuracy','evasion'].map(k=>(seen?.boosts?.[k]||0)/6),
      ...abilities.map(a=>Number(ability===a)),Number(own||!!seen?.ability),Number(!!mon.item),Number(own&&!!dex.items.get(mon.item).megaStone)];
    while(v.length<72)v.push(0);
    const moves=(mon.moves||[]).slice(0,4).map(m=>mechanics.resolve(dex.moves.get(m),{species,types:seen?.typeOverride||species.types,ability,stats:mon.stats||{},mon,seen},ctx));
    for(let i=0;i<4;i++){
      const m=moves[i];
      v.push(...(m?.exists?[...types.map(t=>Number(m.type===t)),(m.basePower||0)/150,typeof m.accuracy==='number'?m.accuracy/100:1,(m.priority||0)/5,
        Number(m.category==='Status'),Number(m.category==='Physical'),Number(m.category==='Special')]:Array(24).fill(0)));
    }
    if(v.length!==168||!v.every(Number.isFinite))throw Error('Invalid typed Pokemon token');
    return v;
  }
  function encode(request,board,ctx,choices,precomputed){
    const side=request.side.id,enemy=side==='p1'?'p2':'p1';
    const own=request.side.pokemon.map((m,i)=>token(m,dex.species.get(m.details.split(',')[0]),true,m.active?ctx.slots[side+(i?'b':'a')]:null,!!m.active,ctx));
    while(own.length<6)own.push(Array(168).fill(0));
    const publicSix=(board.preview||[]).filter(x=>x.startsWith(enemy+'|')).map(x=>dex.species.get(x.split('|')[1].split(',')[0]));
    if(publicSix.length!==6)throw Error('Six public opponent preview species required');
    const opposing=publicSix.map(s=>{
      const record=Object.entries(ctx.mons).find(([,m])=>m.side===enemy&&dex.species.get(m.details.split(',')[0]).baseSpecies===s.baseSpecies);
      const known=record?.[1]||(ctx.sheet?.[s.baseSpecies]?{...ctx.sheet[s.baseSpecies],details:s.name,condition:'100/100'}:null),slot=record?Object.values(ctx.slots).find(x=>x.key===record[0]&&known.active):null;
      const mon=known?{...known,ability:known.ability,item:known.item,moves:known.moves}: {condition:'100/100',moves:[]};
      return token(mon,known?dex.species.get(known.details.split(',')[0]):s,false,slot||known,!!known?.active,ctx);
    });
    let actions=choices.map(()=>Array(84).fill(0)),teacher;
    if(request.teamPreview){
      const p=preview.encode(request,board,choices);actions=p.actions;
      // Weak guide-inspired labels: coverage, safe leads and usable backline.
      // They are not ground-truth wins and never supply an environment reward.
      teacher=choices.map((choice,i)=>{
        const indices=[...choice.slice(5)].map(n=>Number(n)-1);
        let score=0;
        for(let j=0;j<6;j++){
          const damage=indices.map(k=>Math.max(p.pairs[k][j][0],p.pairs[k][j][1]));
          score+=Math.min(2,Math.max(...damage))*.25;
          score-=Number(Math.max(...damage)<.3)*.3;
          score-=indices.filter(k=>p.pairs[k][j][3]>1).length*.025;
          score-=indices.slice(0,2).reduce((n,k)=>n+Math.max(0,p.pairs[k][j][3]-1),0)*.035;
        }
        const picked=indices.map(k=>request.side.pokemon[k]);
        const moves=new Set(picked.flatMap(m=>m.moves||[]));
        score+=Number(moves.has('tailwind')||moves.has('trickroom'))*.08;
        score+=Number(moves.has('ragepowder')||moves.has('followme'))*Number(moves.has('nastyplot')||moves.has('quiverdance'))*.06;
        return {score,switches:0,pivots:0,label_source:'weak_preview_coverage_v1'};
      });
    }else{
      teacher=(precomputed||tactics.encode(request,board,ctx,choices)).tactical.map(x=>({...x,label_source:'weak_tactical_v5_corrected'}));
    }
    return {observation:[...own.flat(),...opposing.flat(),Number(!!request.teamPreview)],actions,teacher};
  }
  return {encode};
};
