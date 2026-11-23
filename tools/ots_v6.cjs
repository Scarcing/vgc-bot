'use strict';
// Only whitelisted public sheet fields enter the actor. Never copy EVs, IVs,
// nature, stat points, simulator stats, or the opponent's selected four.
module.exports = function(dex) {
  const id=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
  const base=x=>dex.species.get(x).baseSpecies;
  function sheet(team) {
    return team.map(m=>({species:m.species, ability:id(m.ability), item:id(m.item),
      moves:m.moves.map(id), gender:m.gender||'', level:m.level||50}));
  }
  function find(sheets,species) { return sheets.find(m=>base(m.species)===base(species)); }
  function apply(ctx,request,sheets) {
    const enemy=request.side.id==='p1'?'p2':'p1';
    ctx.sheet={};
    for(const m of sheets)ctx.sheet[base(m.species)]=m;
    for(const m of Object.values(ctx.mons).filter(m=>m.side===enemy)) {
      const info=find(sheets,m.details.split(',')[0]);if(!info)continue;
      if(!m.otsInitialized){m.item=info.item;m.moves=[...info.moves];m.ability=info.ability;m.otsInitialized=true;}
    }
    for(const slot of Object.values(ctx.slots).filter(m=>m.ident.startsWith(enemy))){
      const info=find(sheets,slot.details.split(',')[0]);if(!info)continue;
      if(!slot.otsInitialized){
        // An already revealed form/ability takes precedence over the base sheet.
        slot.ability=slot.ability||ctx.mons[slot.key]?.ability||info.ability;
        slot.item=ctx.mons[slot.key]?.item;slot.itemKnown=true;slot.otsInitialized=true;
      }
    }
  }
  function extras(request,board,sheets,match,vector,flatten){
    const enemy=request.side.id==='p1'?'p2':'p1';
    const publicOrder=board.preview.filter(x=>x.startsWith(enemy+'|')).map(x=>x.split('|')[1].split(',')[0]);
    const tokens=publicOrder.flatMap(s=>{
      const m=find(sheets,s);if(!m)throw Error('Missing public sheet Pokemon');
      return vector(flatten(m,'sheet'),96);
    });
    const own=request.side.id,other=own==='p1'?'p2':'p1';
    const history=match.history||[];
    const context={game:match.game||1,ownWins:match.score?.[own]||0,foeWins:match.score?.[other]||0,
      history:history.map(x=>({winner:x.winner===own?'own':x.winner===other?'foe':'draw',
        view:x.views[own]}))};
    return [...tokens,...vector(flatten(context,'set'),128)];
  }
  function summary(ctx,side,actions){
    return {seen:Object.values(ctx.mons).filter(m=>m.side===side).map(m=>({species:m.details.split(',')[0],
      moves:m.moves||[]})),actions:actions.slice(-32)};
  }
  return {sheet,find,apply,extras,summary};
};
