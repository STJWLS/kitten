/* PIMC (Perfect Information Monte Carlo) search prototype for Hold'em.
 * The searcher samples opponent holes from the unseen deck, applies a candidate
 * action, and rolls out the rest of the hand with a simple policy. It never
 * reads the real opponent holes.
 */
(function () {
  function cloneGame(g) {
    const data = JSON.parse(JSON.stringify(g, (k, v) => (typeof v === "function" ? undefined : v)));
    const c = Object.create(Object.getPrototypeOf(g));
    Object.assign(c, data);
    ["onUpdate","onLog","onHandLog","onGameOver","onAiAction","onHandResult","onHandStart","onChipMove","onRoundEnd"].forEach((k) => { c[k] = null; });
    return c;
  }
  function cardKey(c) { return c.r + c.s; }
  function shuffle(a) {
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  }
  function strength(hole, board) {
    if (window.HoldemAI) return board && board.length >= 3 ? HoldemAI.postflopStrength(hole, board) : HoldemAI.preflopStrength(hole);
    let v = hole.map((c) => c.v); const hi = Math.max(...v), lo = Math.min(...v);
    return Math.max(0, Math.min(1, (hi + lo) / 28 + (hi === lo ? .4 : 0)));
  }
  function opponentThreshold(game, seat) {
    if (!window.HoldemAI) return 0;
    const acts = (game.history || []).filter((a) => a.seat === seat);
    let t = 0;
    if (acts.some((a) => a.street === "preflop" && a.type === "raise")) t = .58;
    else if (acts.some((a) => a.street === "preflop" && a.type === "call")) t = .30;
    if (acts.some((a) => a.street !== "preflop" && a.type === "raise")) t = Math.max(t, .45);
    return t;
  }
  function drawHole(deck, threshold) {
    for (let k = 0; k < 25; k++) {
      const i = Math.floor(Math.random() * deck.length);
      let j = Math.floor(Math.random() * (deck.length - 1)); if (j >= i) j++;
      const hole = [deck[i], deck[j]];
      if (!window.HoldemAI || HoldemAI.preflopStrength(hole) >= threshold) {
        [i, j].sort((a, b) => b - a).forEach((x) => deck.splice(x, 1));
        return hole;
      }
    }
    return [deck.pop(), deck.pop()];
  }
  // Sample a coherent world: hero cards and board fixed; opponent holes are
  // drawn from a public-action-conditioned range, never their actual cards.
  function sampleWorld(game, heroSeat) {
    const c = cloneGame(game);
    const known = new Set(c.players[heroSeat].hole.concat(c.board || []).map(cardKey));
    const deck = Holdem.makeDeck().filter((x) => !known.has(cardKey(x)));
    shuffle(deck);
    for (const p of c.players) {
      if (p.seat === heroSeat) continue;
      if (p.folded) { p.hole = []; continue; }
      p.hole = drawHole(deck, opponentThreshold(c, p.seat));
    }
    c.deck = deck;
    return c;
  }
  function legalActions(game) {
    const p = game.players[game.actor];
    const toCall = Math.max(0, game.currentBet - p.bet);
    const out = [];
    if (toCall > 0) out.push({ type: "fold" }, { type: "call" });
    else out.push({ type: "check" });
    const max = game.maxRaiseTo(game.actor);
    const min = game.minRaiseTo();
    if (max > game.currentBet && max >= min) {
      const pot = game.pot + game.players.reduce((s, x) => s + x.bet, 0);
      const targets = new Set([min, game.currentBet + Math.round(pot * .5)]);
      for (const t of targets) {
        const a = Math.min(max, Math.max(min, Math.round(t / 10) * 10));
        if (a > game.currentBet) out.push({ type: "raise", amount: a });
      }
    }
    // dedupe raise targets
    const seen = new Set();
    return out.filter((a) => {
      const k = a.type + ":" + (a.amount || 0);
      if (seen.has(k)) return false; seen.add(k); return true;
    });
  }
  function policyAction(game, seat) {
    const p = game.players[seat];
    const toCall = Math.max(0, game.currentBet - p.bet);
    const s = strength(p.hole, game.board);
    const canRaise = game.maxRaiseTo(seat) > game.currentBet && game.maxRaiseTo(seat) >= game.minRaiseTo();
    if (toCall > 0) {
      if (canRaise && s > .68 && Math.random() < .35) return { type: "raise", amount: game.minRaiseTo() };
      if (s > .30) return { type: "call" };
      return { type: "fold" };
    }
    if (canRaise && s > .58 && Math.random() < .45) return { type: "raise", amount: game.minRaiseTo() };
    return { type: "check" };
  }
  function rollout(game, heroSeat, startStack) {
    let guard = 0;
    while (!game._lastHandResult && game.street !== "ended" && guard++ < 120) {
      if (game.actor < 0) break;
      let a = policyAction(game, game.actor);
      if (!game.act(a)) {
        const p = game.players[game.actor];
        const toCall = Math.max(0, game.currentBet - p.bet);
        if (!game.act(toCall > 0 ? { type: "call" } : { type: "check" })) break;
      }
    }
    return (game.players[heroSeat].stack - startStack) / Math.max(1, game.bb);
  }
  function search(game, heroSeat, opts) {
    const o = opts || {}; const sims = Math.max(1, o.sims || 8); const T = o.temperature == null ? 0 : o.temperature;
    // CFR+ subgame solver at heads-up river; PIMC for earlier streets.
    if (window.HoldemCFR && game.street === "river" && !o.noCFR) {
      const active = game.players.filter((p) => !p.folded && p.seat !== heroSeat && !p.allIn);
      if (active.length === 1) {
        const r = window.HoldemCFR.solve(game, heroSeat, active[0].seat, { iterations: o.cfrIterations || 300 });
        return { action: r.action, cfr: r, evals: [], strategy: r.strategy };
      }
    }
    const candidates = legalActions(game);
    const startStack = game.players[heroSeat].stack;
    // Common random numbers: every candidate is evaluated on the same sampled worlds.
    const worlds = [];
    for (let s = 0; s < sims; s++) worlds.push(sampleWorld(game, heroSeat));
    const evals = [];
    for (const action of candidates) {
      let total = 0, n = 0;
      for (const base of worlds) {
        const w = cloneGame(base);
        const ok = w.act(action);
        if (!ok) continue;
        total += rollout(w, heroSeat, startStack); n++;
      }
      evals.push({ action, ev: n ? total / n : -Infinity, n });
    }
    const best = evals.reduce((a, b) => (b.ev > a.ev ? b : a), evals[0]);
    if (T > 0) {
      const ex = evals.map((x) => Math.exp((x.ev - best.ev) / T)); const sum = ex.reduce((a, b) => a + b, 0);
      let r = Math.random() * sum;
      for (let i = 0; i < evals.length; i++) { r -= ex[i]; if (r <= 0) return { ...evals[i], evals }; }
    }
    return { ...best, evals };
  }
  window.HoldemPIMC = { search, legalActions, sampleWorld, policyAction, cloneGame, rollout };
})();
