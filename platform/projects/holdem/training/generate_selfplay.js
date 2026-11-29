#!/usr/bin/env node
/*
 * 生成离线范围模型训练数据。
 * 用法:
 *   node generate_selfplay.js --hands=200 --out=training/data/selfplay.jsonl
 * 训练数据允许看到所有玩家手牌用于打标签；运行时不会使用这些标签。
 */
const fs = require('fs');
const path = require('path');
global.window = global;
global.setTimeout = () => 0;
require(path.join(__dirname, '..', 'web', 'engine.js'));

const args = Object.fromEntries(process.argv.slice(2).map((a) => {
  const [k, v] = a.replace(/^--/, '').split('=');
  return [k, v === undefined ? true : v];
}));
const hands = Number(args.hands || 200);
const outPath = args.out || path.join(__dirname, 'data', 'selfplay.jsonl');
const policyOutPath = args['policy-out'] || '';
const valueOutPath = args['value-out'] || '';
const policyOnly = !!args['policy-only'];
const fast = args.fast !== 'false';
const policyMode = args.policy || 'ai';
const fixedDifficulty = args.difficulty || '';
if (args.model) {
  require(path.resolve(args.model));
  require(path.join(__dirname, '..', 'web', 'range-model-runtime.js'));
}
require(path.join(__dirname, '..', 'web', 'ai.js'));
if (fast) {
  HoldemAI.ITERATIONS.easy = 4;
  HoldemAI.ITERATIONS.medium = 12;
  HoldemAI.ITERATIONS.hard = 24;
  HoldemAI.ITERATIONS.hell = 32;
}
fs.mkdirSync(path.dirname(outPath), { recursive: true });
const out = fs.createWriteStream(outPath, { flags: 'w' });
const policyOut = policyOutPath ? fs.createWriteStream(policyOutPath, { flags: 'w' }) : null;
const valueOut = valueOutPath ? fs.createWriteStream(valueOutPath, { flags: 'w' }) : null;
const DIFFS = ['easy', 'medium', 'hard', 'hell'];
const RULES = ['nolimit', 'potlimit', 'fixedlimit'];
let samples = 0, handNo = 0;

function jsonLine(obj) { out.write(JSON.stringify(obj) + '\n'); }

function softmaxSample(scores, temperature) {
  let total = 0; const ex = scores.map((s) => Math.exp(s / temperature));
  for (const x of ex) total += x;
  let r = Math.random() * total;
  for (let i = 0; i < ex.length; i++) { r -= ex[i]; if (r <= 0) return i; }
  return ex.length - 1;
}
function mixAction(g, seat) {
  const p = g.players[seat];
  const toCall = Math.max(0, g.currentBet - p.bet);
  const board = g.board || [];
  const s = board.length >= 3 ? HoldemAI.postflopStrength(p.hole, board) : HoldemAI.preflopStrength(p.hole);
  const diff = p.difficulty || 'medium';
  const base = { easy: 0.8, medium: 0.6, hard: 0.45, hell: 0.35 }[diff] || 0.6;
  const aggression = 0.45 + Math.random() * 1.5;
  const looseness = base * (0.7 + Math.random() * 1.2);
  const bluff = 0.03 + Math.random() * 0.12;
  const canRaise = g.maxRaiseTo(seat) > g.currentBet && g.maxRaiseTo(seat) >= g.minRaiseTo();
  if (toCall > 0) {
    const scores = [
      0.5 - s * 2.2 + looseness,           // fold
      0.2 + s * 1.4 + (1 - looseness),     // call
      canRaise ? -0.8 + s * 2.8 * aggression + bluff : -9, // raise
    ];
    let idx = softmaxSample(scores, 0.7 + Math.random() * 0.4);
    if (Math.random() < 0.08) idx = Math.floor(Math.random() * (canRaise ? 3 : 2));
    if (idx === 0) return { type: 'fold' };
    if (idx === 1) return { type: 'call' };
  } else {
    const scores = [
      0.9 - s * 1.6 + looseness,           // check
      canRaise ? -0.7 + s * 2.5 * aggression + bluff : -9, // bet
    ];
    let idx = softmaxSample(scores, 0.8 + Math.random() * 0.4);
    if (Math.random() < 0.08) idx = Math.floor(Math.random() * (canRaise ? 2 : 1));
    if (idx === 0) return { type: 'check' };
  }
  // 从多种尺度中抽样，而不是永远 min raise
  const sizes = [0.25, 0.5, 0.75, 1.0, 1.5, 3.0];
  const frac = sizes[Math.floor(Math.random() * sizes.length)];
  const pot = g.pot + g.players.reduce((sum, q) => sum + q.bet, 0);
  let target = g.currentBet + Math.max(g.minRaise, Math.round(pot * frac / 10) * 10);
  target = Math.min(g.maxRaiseTo(seat), Math.max(g.minRaiseTo(), target));
  return { type: 'raise', amount: target };
}
function policyDistribution(g, seat) {
  const p = g.players[seat];
  const toCall = Math.max(0, g.currentBet - p.bet);
  const board = g.board || [];
  const s = board.length >= 3 ? HoldemAI.postflopStrength(p.hole, board) : HoldemAI.preflopStrength(p.hole);
  const diff = p.difficulty || 'medium';
  const base = { easy: 0.8, medium: 0.6, hard: 0.45, hell: 0.35 }[diff] || 0.6;
  const aggression = { easy: 0.8, medium: 1.0, hard: 1.15, hell: 1.3 }[diff] || 1.0;
  const canRaise = g.maxRaiseTo(seat) > g.currentBet && g.maxRaiseTo(seat) >= g.minRaiseTo();
  const scores = [];
  const actions = [];
  if (toCall > 0) {
    actions.push({ type: 'fold' }); scores.push(0.5 - s * 2.2 + base);
    actions.push({ type: 'call' }); scores.push(0.2 + s * 1.4 + (1 - base));
    if (canRaise) { actions.push({ type: 'raise' }); scores.push(-0.8 + s * 2.8 * aggression + 0.05); }
  } else {
    actions.push({ type: 'check' }); scores.push(0.9 - s * 1.6 + base);
    if (canRaise) { actions.push({ type: 'raise' }); scores.push(-0.7 + s * 2.5 * aggression + 0.05); }
  }
  const ex = scores.map((x) => Math.exp(x / 0.65));
  const sum = ex.reduce((a, b) => a + b, 0);
  const probs = ex.map((x) => x / sum);
  // 每种 raise 的概率再按尺度分布拆分
  const out = [];
  for (let i = 0; i < actions.length; i++) {
    if (actions[i].type !== 'raise') { out.push({ action: actions[i], p: probs[i] }); continue; }
    const sizes = [0.35, 0.6, 1.0, 1.5];
    const sw = [0.3, 0.35, 0.25, 0.10];
    for (let k = 0; k < sizes.length; k++) {
      const pot = g.pot + g.players.reduce((sum, q) => sum + q.bet, 0);
      let target = g.currentBet + Math.max(g.minRaise, Math.round(pot * sizes[k] / 10) * 10);
      target = Math.min(g.maxRaiseTo(seat), Math.max(g.minRaiseTo(), target));
      out.push({ action: { type: 'raise', amount: target }, p: probs[i] * sw[k] });
    }
  }
  return out;
}
function sampleFromDistribution(dist) {
  let r = Math.random();
  for (const item of dist) { r -= item.p; if (r <= 0) return item.action; }
  return dist[dist.length - 1].action;
}
function heuristicAction(g, seat) {
  const p = g.players[seat];
  const toCall = Math.max(0, g.currentBet - p.bet);
  const board = g.board || [];
  const s = board.length >= 3 ? HoldemAI.postflopStrength(p.hole, board) : HoldemAI.preflopStrength(p.hole);
  const diff = p.difficulty || 'medium';
  const profile = {
    easy: { raise: 0.72, call: 0.36, bluff: 0.10 },
    medium: { raise: 0.64, call: 0.30, bluff: 0.07 },
    hard: { raise: 0.58, call: 0.25, bluff: 0.05 },
    hell: { raise: 0.52, call: 0.22, bluff: 0.04 },
  }[diff] || { raise: 0.64, call: 0.30, bluff: 0.07 };
  const canRaise = g.maxRaiseTo(seat) > g.currentBet && g.maxRaiseTo(seat) >= g.minRaiseTo();
  if (toCall > 0) {
    if (canRaise && s > profile.raise && Math.random() < 0.55) return { type: 'raise', amount: g.minRaiseTo() };
    if (s >= profile.call || Math.random() < profile.bluff) return { type: 'call' };
    return { type: 'fold' };
  }
  if (canRaise && (s > profile.raise * 0.92 || Math.random() < profile.bluff)) return { type: 'raise', amount: g.minRaiseTo() };
  return { type: 'check' };
}

for (let h = 0; h < hands; h++) {
  const n = 6 + Math.floor(Math.random() * 5);
  const diffMap = {};
  for (let i = 0; i < n; i++) diffMap[i] = fixedDifficulty || DIFFS[Math.floor(Math.random() * DIFFS.length)];
  const betRule = RULES[Math.floor(Math.random() * RULES.length)];
  const stack = 500 + Math.floor(Math.random() * 20) * 100;
  const g = new Holdem.Game({ players: n, totalChips: stack * n, startingStack: stack, difficulties: diffMap, sb: 10, bb: 20, betRule });
  // 这本身就是全 AI 自对弈：把 0 号位也当作 AI 难度，而不是人类默认值。
  g.players[0].difficulty = diffMap[0];
  handNo++;
  const handStartStacks = g.players.map((p) => p.stack);
  g.start();
  const valueRows = [];
  let guard = 0;
  while (!g._lastHandResult && guard++ < 300) {
    const actor = g.actor;
    if (actor < 0) break;
    const view = g.aiView(actor);
    if (!policyOnly && policyMode === 'full') {
      const dist = policyDistribution(g, actor);
      const activeObservers = g.players.filter((p) => p.seat !== actor && !p.folded);
      for (const obs of activeObservers) {
        const ov = g.aiView(obs.seat);
        for (const item of dist) {
          const synthetic = {
            seat: actor, type: item.action.type, amount: item.action.amount || 0,
            street: g.street, boardLength: g.board.length,
            potBefore: g.pot + g.players.reduce((s, p) => s + p.bet, 0),
            toCallBefore: Math.max(0, g.currentBet - g.players[actor].bet),
            raisesBefore: view.raisesThisStreet,
          };
          const targetHistory = ov.history.filter((a) => a.seat === actor).concat([synthetic]);
          jsonLine({
            version: 1, gameId: g.gameId, handNo, playerCount: n,
            observerSeat: obs.seat, targetSeat: actor,
            observerDifficulty: ov.difficulty, targetDifficulty: g.players[actor].difficulty,
            betRule: g.betRule, sb: g.sb, bb: g.bb, street: ov.street,
            board: ov.board.map((c) => ({ r: c.r, s: c.s })),
            observerHole: ov.hole.map((c) => ({ r: c.r, s: c.s })),
            targetHole: g.players[actor].hole.map((c) => ({ r: c.r, s: c.s })),
            pot: ov.pot, currentBet: ov.currentBet, toCall: ov.toCall,
            raisesThisStreet: ov.raisesThisStreet, dealer: ov.dealer,
            observer: { seat: ov.seat, stack: ov.stack, bet: ov.bet },
            target: { seat: actor, stack: g.players[actor].stack, bet: g.players[actor].bet, lastAction: g.players[actor].lastAction || "" },
            players: ov.players.map((p) => ({ seat: p.seat, stack: p.stack, bet: p.bet, folded: p.folded, allIn: p.allIn, lastAction: p.lastAction || "" })),
            history: ov.history, targetHistory,
            sampleWeight: item.p,
          });
          samples++;
        }
      }
    }
    const activeTargets = g.players.filter((p) => p.seat !== actor && !p.folded);
    if (!policyOnly && policyMode !== 'full') for (const target of activeTargets) {
      const targetHistory = view.history.filter((a) => a.seat === target.seat);
      jsonLine({
        version: 1,
        gameId: g.gameId,
        handNo,
        playerCount: n,
        observerSeat: actor,
        targetSeat: target.seat,
        observerDifficulty: view.difficulty,
        targetDifficulty: target.difficulty,
        betRule: g.betRule,
        sb: g.sb, bb: g.bb,
        street: view.street,
        board: view.board.map((c) => ({ r: c.r, s: c.s })),
        observerHole: view.hole.map((c) => ({ r: c.r, s: c.s })),
        targetHole: target.hole.map((c) => ({ r: c.r, s: c.s })),
        pot: view.pot,
        currentBet: view.currentBet,
        toCall: view.toCall,
        raisesThisStreet: view.raisesThisStreet,
        dealer: view.dealer,
        observer: { seat: view.seat, stack: view.stack, bet: view.bet },
        target: { seat: target.seat, stack: target.stack, bet: target.bet, lastAction: target.lastAction || "" },
        players: view.players.map((p) => ({ seat: p.seat, stack: p.stack, bet: p.bet, folded: p.folded, allIn: p.allIn, lastAction: p.lastAction || "" })),
        history: view.history,
        targetHistory,
      });
      samples++;
    }
    const action = policyMode === 'full'
      ? sampleFromDistribution(policyDistribution(g, actor))
      : policyMode === 'heuristic'
        ? heuristicAction(g, actor)
        : policyMode === 'mix'
          ? mixAction(g, actor)
          : HoldemAI.decide(view);
    let actual = action;
    if (!g.act(actual)) {
      const p = g.players[actor];
      const toCall = Math.max(0, g.currentBet - p.bet);
      actual = toCall > 0 ? { type: 'call' } : { type: 'check' };
      g.act(actual);
    }
    if (policyOut && actual) {
      policyOut.write(JSON.stringify({
        version: 1, gameId: g.gameId, handNo, playerCount: n,
        observerSeat: actor, observerDifficulty: view.difficulty,
        street: view.street, board: view.board, history: view.history,
        observerHole: view.hole, observer: { seat: actor, stack: view.stack, bet: view.bet },
        pot: view.pot, currentBet: view.currentBet, toCall: view.toCall,
        raisesThisStreet: view.raisesThisStreet, dealer: view.dealer,
        players: view.players,
        action: actual.type, actionAmount: actual.amount || 0,
      }) + '\n');
    }
    if (valueOut && actual) {
      valueRows.push({
        version: 1, gameId: g.gameId, handNo, playerCount: n,
        observerSeat: actor, observerDifficulty: view.difficulty,
        street: view.street, board: view.board, history: view.history,
        observerHole: view.hole, observer: { seat: actor, stack: view.stack, bet: view.bet },
        pot: view.pot, currentBet: view.currentBet, toCall: view.toCall,
        raisesThisStreet: view.raisesThisStreet, dealer: view.dealer,
        players: view.players,
        action: actual.type, actionAmount: actual.amount || 0,
        handStartStack: handStartStacks[actor],
      });
    }
  }
  if (valueOut) {
    for (const row of valueRows) {
      const p = g.players[row.observerSeat];
      row.utility = (p.stack - row.handStartStack) / Math.max(1, g.bb);
      row.finalStack = p.stack;
      row.resultWinners = g._lastHandResult ? g._lastHandResult.winners : [];
      valueOut.write(JSON.stringify(row) + '\n');
    }
  }
}
out.end();
console.log(JSON.stringify({ hands: hands, samples: samples, out: outPath }));
