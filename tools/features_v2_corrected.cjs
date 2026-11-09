'use strict';
// Inputs are exclusively a seat's request and public board. No Battle object access.
module.exports = function features(dex) {
  const mechanics=require('./mechanics_v5.cjs')(dex),tactics=require('./tactics_train5.cjs')(dex);
  const types = ['Normal','Fire','Water','Electric','Grass','Ice','Fighting','Poison','Ground','Flying','Psychic','Bug','Rock','Ghost','Dragon','Dark','Steel','Fairy'];
  const statuses = ['brn','par','slp','psn','tox','frz'];
  const clamp = (x, scale=1) => Math.max(-4, Math.min(4, Number(x || 0) / scale));
  function hp(condition) {
    const match = String(condition || '').match(/^(\d+)(?:\/(\d+))?/);
    return match ? [1, Number(match[1]) / Number(match[2] || 100)] : [0, 0];
  }
  function species(mon) { return dex.species.get((mon?.details || '').split(',')[0]); }
  function monFeatures(mon, own) {
    if (!mon) return Array(36).fill(0);
    const s = species(mon), stats = own ? (mon.stats || {}) : {};
    const out = [...hp(mon.condition), Number(!String(mon.condition).includes('fnt')), Number(!!mon.active),
      ...['atk','def','spa','spd','spe'].map(k => clamp(stats[k], 300)),
      ...types.map(t => Number(s.types?.includes(t))),
      ...statuses.map(t => Number(String(mon.condition).split(' ').includes(t))),
      Number(!!s.exists), Number(own), 1];
    return out;
  }
  function observation(request, board) {
    const own = request.side.id, foe = own === 'p1' ? 'p2' : 'p1';
    const out = request.side.pokemon.flatMap(m => monFeatures(m, true));
    while (out.length < 216) out.push(0);
    for (const slot of ['a','b']) out.push(...monFeatures(board[foe + slot], false));
    out.push(Number(!!request.teamPreview), Number(!!request.forceSwitch), Number(!!request.active), clamp(board.turn, 30));
    for (const w of ['SunnyDay','RainDance','Sandstorm','Snow','DesolateLand','PrimordialSea']) out.push(Number(board.weather === w));
    while (out.length < 320) out.push(0);
    return out.slice(0,320);
  }
  function effectiveness(moveType, mon) {
    const s = species(mon);
    return !s.exists ? 1 : !dex.getImmunity(moveType, s.types) ? 0 : 2 ** dex.getEffectiveness(moveType, s.types);
  }
  function action(choice, request, board, ctx=tactics.initial()) {
    const out = Array(128).fill(0), mons = request.side.pokemon;
    if (choice.startsWith('team ')) {
      [...choice.slice(5)].forEach((n, i) => {
        const f = monFeatures(mons[Number(n)-1], true);
        f.slice(0,32).forEach((x,j) => { out[i*32+j] = x; });
      });
      return out;
    }
    const foe = request.side.id === 'p1' ? 'p2' : 'p1';
    choice.split(', ').forEach((c, i) => {
      const parts = c.split(' '), offset = i*64;
      out[offset + ['pass','switch','move'].indexOf(parts[0])] = 1;
      if (parts[0] === 'switch') {
        monFeatures(mons[Number(parts[1])-1], true).forEach((x,j) => { out[offset+4+j]=x; });
        return;
      }
      if (parts[0] !== 'move') return;
      const requested = request.active[i].moves[Number(parts[1])-1];
      const entity=tactics.entity(mons[i],ctx,request.side.id+(i?'b':'a'),true,c.includes(' mega'));
      const m=mechanics.resolve(dex.moves.get(requested.id||requested.move),entity,ctx);
      const target = Number(parts[2]) || 0, own = species(mons[i]), stats = mons[i].stats || {};
      const targetMon = target < 0 ? mons[-target-1] : target > 0 ? board[foe+(target===1?'a':'b')] : null;
      const scalars = [Number(c.includes(' mega')), Number(target<0), Number(target>0), target/2,
        clamp(m.basePower,150), typeof m.accuracy === 'number' ? m.accuracy/100 : 1, clamp(m.priority,5),
        Number(m.category==='Physical'), Number(m.category==='Special'), Number(m.category==='Status'),
        Number(entity.types?.includes(m.type)), clamp(stats[m.category==='Physical'?'atk':'spa'],300),
        clamp(stats.spe,300), Number(!!targetMon), ...hp(targetMon?.condition),
        effectiveness(m.type,board[foe+'a'])/4, effectiveness(m.type,board[foe+'b'])/4,
        Number(target<0 && m.category!=='Status'), Number(['allAdjacent','allAdjacentFoes'].includes(requested.target)),
        Number(!!m.flags?.protect), Number(!!m.flags?.contact), Number(!!m.recoil), Number(!!m.drain),
        Number(!!m.heal), Number(!!m.selfSwitch), Number(!!m.boosts), Number(!!m.secondary),
        Number(!!m.volatileStatus), clamp(requested.pp,32)];
      scalars.forEach((x,j) => {out[offset+4+j] = x;});
      types.forEach((t,j) => {out[offset+36+j] = Number(m.type===t);});
      if (targetMon) out[offset+54] = effectiveness(m.type,targetMon)/4;
    });
    return out;
  }
  return {observation, action};
};
