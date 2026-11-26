// Frozen Stage 5 Final BO3 baseline adapter: public OTS inputs, original 3241/532 encoding.
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const {Dex} = require('../vendor/pokemon-showdown/dist/sim');
const {enumerate, observation, actionTokens, updateBoard, vector, baselineInfo} = require('./stage5_bridge.cjs');
const dex = Dex.mod('champions');
const tactics = require('./tactics_train5.cjs')(dex);
const typed = require('./features_v6.cjs')(dex);
const ots = require('./ots_v6.cjs')(dex);
const v2 = require('./features_v2_corrected.cjs')(dex);
const mechanics = require('./mechanics_v5.cjs')(dex);
const priors = JSON.parse(fs.readFileSync(path.join(__dirname, '../data/usage/2026-09/priors.json'), 'utf8'));
const beliefTools = require('./beliefs_v5.cjs')(dex, priors);
const types = ['Normal','Fire','Water','Electric','Grass','Ice','Fighting','Poison','Ground','Flying','Psychic','Bug','Rock','Ghost','Dragon','Dark','Steel','Fairy'];

function createView() {
  return {board: {preview: [], facts: []}, history: [], context: tactics.initial(), tracker: new beliefTools.Tracker()};
}

function update(view, line) {
  updateBoard(view.board, line);
  tactics.update(view.context, line);
  view.tracker.event(line, view.context);
  view.history.push(line);
  if (view.history.length > 128) view.history.shift();
}

function resolvedMove(request, context, slot, index, mega) {
  const selected = request.active[slot].moves[index];
  const actor = tactics.entity(request.side.pokemon[slot], context, request.side.id + (slot ? 'b' : 'a'), true, mega);
  return {actor, move: mechanics.resolve(dex.moves.get(selected.id || selected.move), actor, context)};
}

function actionExtra(choice, request, context) {
  if (choice.startsWith('team ')) return Array(64).fill(0);
  const output = choice.split(', ').flatMap((part, slot) => {
    const words = part.split(' ');
    if (words[0] !== 'move') return Array(32).fill(0);
    const {actor, move} = resolvedMove(request, context, slot, Number(words[1]) - 1, words.includes('mega'));
    return [...types.map(type => Number(move.type === type)), move.basePower / 150,
      typeof move.accuracy === 'number' ? move.accuracy / 100 : 1, (move.priority || 0) / 5,
      Number(move.category === 'Physical'), Number(move.category === 'Special'), Number(move.category === 'Status'),
      Number(move.self?.volatileStatus === 'mustrecharge'), -(move.self?.boosts?.spa || 0) / 6,
      Number(move.typeChanged), Number(move.unresolvedTypeCallback), Number(!!move.flags?.sound),
      Number(!!move.selfSwitch), Number(actor.types.includes(move.type)), Number(!!move.typeChangerBoosted)];
  });
  while (output.length < 64) output.push(0);
  return output;
}

function encode(view, request) {
  const {board, history, context, tracker} = view;
  const choices = enumerate(request, board);
  if (view.sheet) ots.apply(context, request, view.sheet);
  const beliefs = tracker.snapshot(request, context);
  const tactical = tactics.encode(request, board, context, choices);
  const pokemon = typed.encode(request, board, context, choices, tactical);
  const enemy = request.side.id === 'p1' ? 'p2' : 'p1';
  const beliefVector = board.preview.filter(line => line.startsWith(enemy + '|')).flatMap(line => {
    const species = dex.species.get(line.split('|')[1].split(',')[0]);
    const b = beliefs[species.baseSpecies] || beliefTools.posterior(species.name, {...ots.find(view.sheet || [], species.name), itemKnown: true}, context, enemy, Object.values(tracker.constraints).flat());
    if (!b) return Array(12).fill(0);
    const items = b.item_probabilities, abilities = b.ability_probabilities;
    return [items.choicescarf || 0, Number(Object.keys(items).length === 1), Number(Object.keys(abilities).length === 1),
      b.effective_speed_range[0] / 300, b.effective_speed_range[1] / 300, b.effective_speed_mean / 300,
      Math.min(1, b.observations / 8), abilities.swiftswim || 0, abilities.chlorophyll || 0,
      abilities.unburden || 0, abilities.levitate || 0, 1];
  });
  const audit = (request.active || []).flatMap((slot, i) => (slot?.moves || []).map((_, index) => {
    const {move} = resolvedMove(request, context, i, index, false);
    return {slot: i, move: move.id, type: move.type, power: move.basePower,
      conversion: move.conversion, unresolved: move.unresolvedTypeCallback};
  }));
  // Match the frozen offline bridge's feature ordering. Parity is checked on player-stream requests.
  return {choices, observation: [...observation(request, history, board), ...v2.observation(request, board),
      ...tactical.observation, ...pokemon.observation, ...beliefVector],
    actions: choices.map((choice, i) => [...vector(actionTokens(choice, request), 128),
      ...v2.action(choice, request, board, context), ...tactical.actions[i], ...pokemon.actions[i],
      ...actionExtra(choice, request, context)]),
    action_classes: tactical.action_classes, tactical: tactical.tactical, beliefs, mechanics_audit: audit,
    evidence: {request, history, board}, baseline: choices.map(choice => baselineInfo(choice, request, board))};
}

module.exports = {createView, update, encode};
