'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {Dex, Teams, TeamValidator} = require('../vendor/pokemon-showdown/dist/sim');

const root = path.resolve(__dirname, '..');
const libraryDir = path.resolve(root, '../vgc-lab/data');
const output = path.join(root, 'artifacts/compare5-20261106');
const format = 'gen9championsvgc2026regmc';
const dex = Dex.mod('champions');
const validator = new TeamValidator(format);
const read = async file => JSON.parse((await fs.readFile(file, 'utf8')).replace(/^\uFEFF/, ''));
const base = name => dex.species.get(name).baseSpecies || name;
const overlaps = (a, b) => a.filter(species => b.includes(species)).length >= 5;

async function loadPaste(hash) {
  for (const folder of [path.join(output, 'pastes'), path.join(libraryDir, 'pastes'), path.join(root, 'data/stage3-sources/pastes')]) {
    try { return (await read(path.join(folder, `${hash}.json`))).raw; }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
  const url = `https://pokepast.es/${hash}/json`;
  const response = await fetch(url, {signal: AbortSignal.timeout(10000), redirect: 'error'});
  if (!response.ok) throw Error(`PokéPaste HTTP ${response.status}`);
  const {paste: raw} = await response.json();
  if (typeof raw !== 'string') throw Error('No export in PokéPaste response');
  await fs.writeFile(path.join(output, 'pastes', `${hash}.json`), JSON.stringify({url, raw}), {flag:'wx'});
  return raw;
}

function parse(raw) {
  const sets = Teams.import(raw || '');
  if (!sets || sets.length !== 6 || (raw.match(/^(?:EVs|SPs):/gm) || []).length !== 6) {
    throw Error('Requires six published stat-point spreads');
  }
  for (const set of sets) {
    const values = Object.values(set.evs || {});
    const total = values.reduce((sum, value) => sum + value, 0);
    if (!set.nature || !set.ability || set.moves.length !== 4 || total < 1 || total > 66 ||
        values.some(value => !Number.isInteger(value) || value < 0 || value > 32)) {
      throw Error('Incomplete or incompatible Champions set');
    }
    set.level = 50;
  }
  const problems = validator.validateTeam(sets);
  if (problems) throw Error(problems.join('; '));
  return sets;
}

async function main() {
  const library = await read(path.join(libraryDir, 'teams.json'));
  if (library.format !== format) throw Error('Unexpected library regulation');
  const references = ['data/curated/corpus.json', 'data/curated-stage3/corpus.json',
    'artifacts/stage2/corpus.json', 'artifacts/compare5-20261104/corpus.json'];
  const seen = (await Promise.all(references.map(name => read(path.join(root, name))))).flatMap(
    corpus => ['train', 'validation', 'test'].flatMap(split => corpus[split] || []));
  const knownPastes = new Set(seen.map(team => team.paste));
  const candidates = library.teams.filter(team => team.hasEVs && team.pokemon.length === 6 &&
    !knownPastes.has(team.paste) && !seen.some(old => overlaps(team.pokemon.map(base), old.species)));
  const accepted = [], skipped = [];
  await fs.mkdir(path.join(output, 'pastes'), {recursive:true});
  for (const team of candidates) {
    const hash = team.paste.match(/^https:\/\/pokepast\.es\/([a-f0-9]{16})\/?$/i)?.[1];
    if (!hash) continue;
    try {
      const raw = await loadPaste(hash);
      const sets = parse(raw);
      const species = sets.map(set => base(set.species)).sort();
      if ([...seen, ...accepted].some(old => overlaps(species, old.species))) throw Error('Shares five species with a reference or selected team');
      accepted.push({id:team.id, title:team.title, event:team.event, date:team.date,
        paste:team.paste, species, family:species.join('|'), packed:Teams.pack(sets),
        source_sha256:createHash('sha256').update(raw).digest('hex')});
    } catch (error) { skipped.push({id:team.id, reason:error.message}); }
  }
  if (accepted.length < 8) throw Error(`Only ${accepted.length} fresh legal teams: ${JSON.stringify(skipped)}`);
  const corpus = {format, source_url:'https://hkvgc-tool.vercel.app/team-library', repository_url:library.url,
    library_updated_at:library.updatedAt, references, test:accepted, skipped};
  await fs.writeFile(path.join(output, 'corpus.json'), JSON.stringify(corpus, null, 2) + '\n', {flag:'wx'});
  console.log(JSON.stringify({candidates:candidates.length, accepted:accepted.length, skipped,
    events:[...new Set(accepted.map(team => team.event))]}, null, 2));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
