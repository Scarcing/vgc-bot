'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const readline = require('node:readline');
const {spawn} = require('node:child_process');
const live = require('../tools/live_stage5_features.cjs');
const {normalizeRequest} = require('../tools/live_v5.cjs');

async function main() {
  const corpus = JSON.parse(fs.readFileSync('data/curated-stage3/corpus.json'));
  const child = spawn(process.execPath, ['tools/stage5_bridge.cjs'], {stdio: ['pipe', 'pipe', 'inherit']});
  const lines = readline.createInterface({input: child.stdout});
  const send = value => child.stdin.write(JSON.stringify(value) + '\n');
  const coverage = new Set();
  let requests = 0;
  let views, histories;
  try {
    for await (const line of lines) {
      const msg = JSON.parse(line);
      if (msg.type === 'fatal') throw Error(msg.message);
      if (msg.type === 'ready') {
        views = {p1: live.createView(), p2: live.createView()};
        histories = {p1: [], p2: []};
        send({type:'start', teams:corpus.test.slice(0,2).map(team => team.packed),
          seed:[20,26,11,9], audit:true, baseline_seats:[]});
      } else if (msg.type === 'request') {
        const {seat, evidence} = msg;
        const previous = histories[seat];
        let overlap = Math.min(previous.length, evidence.history.length);
        while (overlap && !previous.slice(-overlap).every((event, i) => event === evidence.history[i])) overlap--;
        for (const event of evidence.history.slice(overlap)) {
          if (event.startsWith('|error|')) views[seat].history.push(event);
          else live.update(views[seat], event);
        }
        histories[seat] = evidence.history;
        const raw = {...evidence.request, rqid: 100 + requests, side: {...evidence.request.side, name: 'Ladder User'}};
        if (!raw.forceSwitch) raw.noCancel = true;
        const encoded = live.encode(views[seat], normalizeRequest(raw, seat));
        for (const key of ['choices', 'observation', 'actions', 'action_classes']) {
          assert(JSON.stringify(encoded[key]) === JSON.stringify(msg[key]), `${seat} ${msg.phase} ${msg.turn} ${key}`);
        }
        assert(encoded.observation.every(Number.isFinite));
        assert(encoded.actions.every(action => action.every(Number.isFinite)));
        coverage.add(msg.phase);
        requests++;
        const index = msg.tactical.reduce((best, action, i) => action.score > msg.tactical[best].score ? i : best, 0);
        send({type:'choose', seat, id:msg.id, index});
        if (requests > 120) throw Error('Parity fixture exceeded request budget');
      } else if (msg.type === 'end') {
        break;
      }
    }
    assert.deepEqual(coverage, new Set(['preview', 'move', 'switch']));
    console.log(`Stage 5 parity passed for ${requests} requests covering both seats and all three phases.`);
  } finally {
    lines.close();
    child.kill();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
