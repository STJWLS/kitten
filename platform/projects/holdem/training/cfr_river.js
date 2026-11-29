/* CFR+ river subgame prototype.
 * Solves a simplified one-opponent river betting tree with sampled opponent
 * hands and range-conditioned chance sampling. It does not use real hidden
 * opponent cards.
 */
(function () {
  function cardKey(c) { return c.r + c.s; }
  function strengthRange(game, seat) {
    if (!window.HoldemAI) return 0;
    const acts = (game.history || []).filter((a) => a.seat === seat);
    if (acts.some((a) => a.street === "river" && a.type === "raise")) return .45;
    if (acts.some((a) => a.type === "raise")) return .35;
    return 0;
  }
  function opponentCombos(game, heroSeat, oppSeat) {
    const known = new Set(game.players[heroSeat].hole.concat(game.board || []).map(cardKey));
    const deck = Holdem.makeDeck().filter((c) => !known.has(cardKey(c)));
    const out = [];
    const th = strengthRange(game, oppSeat);
    for (let i = 0; i < deck.length; i++) for (let j = i + 1; j < deck.length; j++) {
      const hole = [deck[i], deck[j]];
      if (window.HoldemAI && HoldemAI.preflopStrength(hole) < th) continue;
      out.push(hole);
    }
    return out.length ? out : [[deck.pop(), deck.pop()]];
  }
  function fromGame(game, heroSeat, oppSeat, oppHole) {
    const h = game.players[heroSeat], o = game.players[oppSeat];
    return {
      hHole: h.hole.map((c) => ({ ...c })), oHole: oppHole.map((c) => ({ ...c })),
      board: (game.board || []).map((c) => ({ ...c })),
      pot: game.pot + game.players.reduce((s, p) => s + p.bet, 0),
      stackH: h.stack, stackO: o.stack, betH: h.bet, betO: o.bet,
      currentBet: game.currentBet, futureH: 0, futureO: 0,
      last: "", terminal: false, heroFold: false, oppFold: false,
    };
  }
  function toCall(s, who) { return Math.max(0, s.currentBet - (who === 0 ? s.betH : s.betO)); }
  function pay(s, who, amt) {
    s.pot += amt;
    if (who === 0) { s.futureH += amt; s.stackH -= amt; s.betH += amt; }
    else { s.futureO += amt; s.stackO -= amt; s.betO += amt; }
  }
  function showdownValue(s) {
    const a = Holdem.bestHand(s.hHole.concat(s.board));
    const b = Holdem.bestHand(s.oHole.concat(s.board));
    const cmp = Holdem.compareRank(a, b);
    if (cmp > 0) return s.pot - s.futureH;
    if (cmp < 0) return -s.futureH;
    return s.pot / 2 - s.futureH;
  }
  function terminalValue(s) {
    if (s.heroFold) return -s.futureH;
    if (s.oppFold) return s.pot - s.futureH;
    return showdownValue(s);
  }
  function cloneState(s) { return JSON.parse(JSON.stringify(s)); }
  function heroActions(s) {
    const out = [];
    if (s.stage === 3) return [{ type: "fold" }, { type: "call" }];
    if (toCall(s, 0) > 0) out.push({ type: "fold" }, { type: "call" });
    else out.push({ type: "check" });
    if (s.maxTo > s.currentBet) out.push({ type: "raise", amount: s.raiseTo });
    return out;
  }
  function oppActions(s) {
    const out = [];
    if (s.stage === 2) return [{ type: "fold" }, { type: "call" }];
    if (toCall(s, 1) > 0) out.push({ type: "fold" }, { type: "call" });
    else out.push({ type: "check" }, { type: "bet", amount: s.betTo });
    return out;
  }
  function apply(s, who, action) {
    const c = cloneState(s);
    c.last = (c.last || "") + who + action.type + ":" + (action.amount || 0) + "|";
    if (who === 0) {
      if (action.type === "fold") { c.heroFold = true; c.terminal = true; return c; }
      if (action.type === "check") { c.stage = 1; return c; } // opponent acts
      if (action.type === "call") { pay(c, 0, toCall(c, 0)); c.terminal = true; return c; }
      if (action.type === "raise") {
        const target = Math.min(s.maxTo, Math.max(s.minTo, action.amount));
        pay(c, 0, target - c.betH); c.currentBet = c.betH; c.stage = 2; return c; // opp responds
      }
    } else {
      if (action.type === "fold") { c.oppFold = true; c.terminal = true; return c; }
      if (action.type === "check") { c.terminal = true; return c; }
      if (action.type === "call") { pay(c, 1, toCall(c, 1)); c.terminal = true; return c; }
      if (action.type === "bet") {
        const target = Math.min(s.maxTo, Math.max(s.minTo, action.amount));
        pay(c, 1, target - c.betO); c.currentBet = c.betO; c.stage = 3; return c; // hero responds
      }
    }
    return c;
  }
  function solve(game, heroSeat, oppSeat, opts) {
    const o = opts || {}; const iters = o.iterations || 4000;
    const combos = opponentCombos(game, heroSeat, oppSeat);
    const regrets = new Map(), strat = new Map();
    const zero = [0, 0, 0];
    function stratFor(key, n) {
      const r = regrets.get(key) || Array(n).fill(0);
      let pos = 0; for (const x of r) if (x > 0) pos += x;
      return pos > 0 ? r.map((x) => (x > 0 ? x / pos : 0)) : Array(n).fill(1 / n);
    }
    function cfr(s, actor, history, root) {
      if (s.terminal) return terminalValue(s);
      const key = actor === 0 ? "H|" + history : "O|" + s.oKey + "|" + history;
      const actions = actor === 0 ? heroActions(s) : oppActions(s);
      const strategy = stratFor(key, actions.length);
      const utils = [];
      for (let i = 0; i < actions.length; i++) {
        const child = apply(s, actor, actions[i]);
        const next = child.terminal ? 1 - actor : (child.stage === 1 || child.stage === 2 ? 1 : 0);
        utils.push(cfr(child, next, history + actor + actions[i].type + ":" + (actions[i].amount || 0) + "|", false));
      }
      const nodeUtil = utils.reduce((a, v, i) => a + strategy[i] * v, 0);
      let R = regrets.get(key); if (!R) { R = Array(actions.length).fill(0); regrets.set(key, R); }
      let S = strat.get(key); if (!S) { S = Array(actions.length).fill(0); strat.set(key, S); }
      for (let i = 0; i < actions.length; i++) {
        R[i] = Math.max(0, R[i] + (utils[i] - nodeUtil));
        S[i] += strategy[i];
      }
      return nodeUtil;
    }
    for (let it = 0; it < iters; it++) {
      const hole = combos[Math.floor(Math.random() * combos.length)];
      const s = fromGame(game, heroSeat, oppSeat, hole);
      const h = game.players[heroSeat], p = game.players[oppSeat];
      s.maxTo = h.stack + h.bet; s.minTo = Math.max(game.bb, game.currentBet + Math.max(game.minRaise, game.bb));
      s.raiseTo = Math.min(s.maxTo, Math.max(s.minTo, game.currentBet + Math.round((s.pot * .5) / 10) * 10));
      s.betTo = Math.min(p.stack + p.bet, Math.max(game.bb, Math.round(s.pot * .5 / 10) * 10));
      s.oKey = cardKey(hole[0]) + cardKey(hole[1]);
      cfr(s, 0, "", true);
    }
    // root average strategy
    const root = fromGame(game, heroSeat, oppSeat, combos[0]);
    const h = game.players[heroSeat];
    root.maxTo = h.stack + h.bet; root.minTo = Math.max(game.bb, game.currentBet + Math.max(game.minRaise, game.bb));
    root.raiseTo = Math.min(root.maxTo, Math.max(root.minTo, game.currentBet + Math.round((root.pot * .5) / 10) * 10)); root.betTo = Math.min(game.players[oppSeat].stack + game.players[oppSeat].bet, Math.max(game.bb, Math.round(root.pot * .5 / 10) * 10));
    const actions = heroActions(root);
    const key = "H|"; const S = strat.get(key) || Array(actions.length).fill(1 / actions.length); const sum = S.reduce((a, b) => a + b, 0);
    let best = 0; for (let i = 1; i < S.length; i++) if (S[i] > S[best]) best = i;
    return { action: actions[best], strategy: S.map((x) => x / sum), actions, iterations: iters };
  }
  window.HoldemCFR = { solve, opponentCombos };
})();
