'use strict';
// Experimental stage-four input builder. Not connected to the stage-three policy.
// Only the own request and public |poke| preview entries are accepted.
module.exports = function previewFeatures(dex) {
  const mechanics=require('./mechanics_v5.cjs')(dex);
  const canonical = ['Normal','Fire','Water','Electric','Grass','Ice','Fighting','Poison','Ground','Flying','Psychic','Bug','Rock','Ghost','Dragon','Dark','Steel','Fairy'];
  const effectiveness = (type, target) => !dex.getImmunity(type, target.types) ? 0 : 2 ** dex.getEffectiveness(type, target.types);
  function encode(request, board, choices) {
    if (!request.teamPreview) throw Error('Preview features require a team-preview request');
    const foeSide = request.side.id === 'p1' ? 'p2' : 'p1';
    const foe = (board.preview || []).filter(x => typeof x === 'string' && x.split('|')[0] === foeSide)
      .map(x => dex.species.get(x.split('|')[1].split(',')[0]));
    if (foe.length !== 6 || foe.some(x => !x.exists)) throw Error('Exactly six valid public opponent species required');
    const own = request.side.pokemon.map(p => ({pokemon:p, species:dex.species.get(p.details.split(',')[0])}));
    if (own.length !== 6 || own.some(x => !x.species.exists)) throw Error('Exactly six own Pokemon required');
    // Pair descriptors are inputs for a learned model, not damage or win probabilities.
    // Opponent types/base stats are public dex data; moves/items/spreads are not read.
    const pairs = own.map(({pokemon, species}) => foe.map(target => {
      const stone=dex.items.get(pokemon.item),name=typeof stone.megaStone==='string'?stone.megaStone:stone.megaStone?.[species.name]||stone.megaStone?.[species.baseSpecies];
      const mega=name?dex.species.get(name):null;
      const forms=[{species,ability:pokemon.ability||pokemon.baseAbility}];
      if(mega?.exists)forms.push({species:mega,ability:mega.abilities[0]});
      const moves = forms.flatMap(form=>(pokemon.moves || []).map(m => ({...mechanics.resolve(dex.moves.get(m),{species:form.species,types:form.species.types,ability:(form.ability||'').toLowerCase().replace(/[^a-z0-9]/g,''),stats:pokemon.stats||{},mon:pokemon},{}),actorTypes:form.species.types}))).filter(m => m.exists && m.category !== 'Status');
      const power = category => Math.max(0, ...moves.filter(m => m.category === category).map(m =>
        (m.basePower || 0) / 150 * effectiveness(m.type, target) * (m.actorTypes.includes(m.type) ? 1.5 : 1)));
      return [power('Physical'), power('Special'), Math.max(0, ...moves.map(m => effectiveness(m.type, target))),
        Math.max(...target.types.map(t => effectiveness(t, species))), species.baseStats.spe / Math.max(1, target.baseStats.spe)];
    }));
    const tokens = species => [
      ...canonical.map(t => Number(species.types.includes(t))),
      ...['hp','atk','def','spa','spd','spe'].map(k => species.baseStats[k] / 200),
    ];
    const observation = [...own.flatMap(x => tokens(x.species)), ...foe.flatMap(tokens), ...pairs.flat(2)];
    const actions = choices.map(choice => {
      if (!/^team [1-6]{4}$/.test(choice)) throw Error('Expected a bring-four preview action');
      const selected = [...choice.slice(5)].map(n => Number(n) - 1);
      if (new Set(selected).size !== 4) throw Error('Duplicate selected Pokemon');
      const coverage = foe.flatMap((_, j) => [
        Math.max(...selected.map(i => pairs[i][j][0])),
        Math.max(...selected.map(i => pairs[i][j][1])),
        selected.filter(i => pairs[i][j][2] >= 2).length / 4,
        selected.filter(i => pairs[i][j][3] > 1).length / 4,
      ]);
      const leads = selected.slice(0, 2).flatMap(i => pairs[i].flat());
      return [...coverage, ...leads];
    });
    return {observation, actions, own_species:own.map(x => x.species.name), foe_species:foe.map(x => x.name), pairs,
      semantics:'Public dex matchup descriptors, not a damage calculator, teacher label or guarantee of a counter'};
  }
  return {encode};
};
