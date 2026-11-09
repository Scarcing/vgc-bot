'use strict';
// Public/own information only. Resolve type callbacks from the pinned Champions Dex.
module.exports=function(dex){
  const id=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
  const conversions=new Set(['pixilate','aerilate','dragonize','refrigerate','galvanize','normalize','liquidvoice']);
  function resolve(original,attacker,ctx={}){
    const move={...original,flags:{...original.flags}};
    const suppressed=attacker.seen?.volatiles?.gastroacid||Object.values(ctx.slots||{}).some(s=>s.ability==='neutralizinggas'&&!String(s.condition).startsWith('0'));
    const ability=dex.abilities.get(suppressed?'':attacker.ability),item=dex.items.get(attacker.mon?.item||attacker.item);
    let weather=ctx.weatherSuppressed?'':attacker.ability==='megasol'?'sunnyday':id(ctx.weather);
    if(weather==='snow')weather='snowscape';
    const terrain=Object.keys(ctx.fields||{}).find(x=>/terrain$/.test(x))||'';
    const pokemon={species:attacker.species,volatiles:attacker.seen?.volatiles||{},terastallized:false,
      getTypes:()=>attacker.types, effectiveWeather:()=>weather,
      ignoringItem:()=>!!ctx.fields?.magicroom||!!pokemon.volatiles.embargo||ability.id==='klutz',getItem:()=>item,
      isGrounded:()=>!!ctx.fields?.gravity||!!pokemon.volatiles.ingrain||(!pokemon.ignoringItem()&&item.id==='ironball')||
        (!attacker.types.includes('Flying')&&!['levitate','eelevate'].includes(ability.id)&&!pokemon.volatiles.magnetrise&&!pokemon.volatiles.telekinesis&&(pokemon.ignoringItem()||item.id!=='airballoon'))};
    const engine={dex,effect:ability,activeMove:move,field:{terrain},debug(){},
      runEvent:(event,_a,_b,_m,fallback)=>event==='Memory'?(item.onMemory||fallback):event==='Drive'?(item.onDrive||fallback):fallback,
      chainModify:factor=>Array.isArray(factor)?factor[0]/factor[1]:factor};
    const supportedMoves=new Set(['weatherball','terrainpulse','revelationdance','judgment','multiattack','technoblast','naturalgift','aurawheel','ivycudgel','ragingbull','terablast']);
    // Normalize has higher event priority; the other conversion abilities run after move type callbacks.
    if(ability.id==='normalize')ability.onModifyType.call(engine,move,pokemon);
    if(supportedMoves.has(move.id)&&move.onModifyType)move.onModifyType.call(engine,move,pokemon);
    if(conversions.has(ability.id)&&ability.id!=='normalize')ability.onModifyType.call(engine,move,pokemon);
    let multiplier=1;
    if(move.typeChangerBoosted&&ability.onBasePower)multiplier=ability.onBasePower.call(engine,move.basePower,pokemon,null,move)||1;
    if(move.id==='weatherball'&&['sunnyday','desolateland','raindance','primordialsea','sandstorm','hail','snow','snowscape'].includes(weather))move.basePower*=2;
    if(move.id==='terrainpulse'&&terrain&&pokemon.isGrounded())move.basePower*=2;
    if(move.id==='naturalgift'&&item.naturalGift&&!pokemon.ignoringItem())move.basePower=item.naturalGift.basePower;
    if(move.id==='terablast'&&pokemon.terastallized&&attacker.stats.atk>attacker.stats.spa)move.category='Physical';
    move.basePower=(move.basePower||0)*multiplier;
    return {...move,resolved:true,resolvedFrom:original.type,typeChanged:move.type!==original.type,conversion:move.typeChangerBoosted?ability.id:null,
      unresolvedTypeCallback:!!original.onModifyType&&!supportedMoves.has(move.id)};
  }
  return {resolve,conversions};
};
