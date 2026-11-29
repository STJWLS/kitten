/* Exact range-vector expectation model for a heads-up river betting subgame.
 * Enumerates the opponent's range (no hand/action sampling) and computes
 * weighted chip EV for each Hero action.
 */
(function () {
  function ck(c) { return c.r + c.s; }
  const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
  function strength(h,b){return window.HoldemAI? (b&&b.length>=3?HoldemAI.postflopStrength(h,b):HoldemAI.preflopStrength(h)):0;}
  function threshold(g,seat){
    if(!window.HoldemAI)return 0;
    const acts=(g.history||[]).filter(a=>a.seat===seat);let t=0;
    if(acts.some(a=>a.street==="preflop"&&a.type==="raise"))t=.58;
    else if(acts.some(a=>a.street==="preflop"&&a.type==="call"))t=.30;
    if(acts.some(a=>a.street!=="preflop"&&a.type==="raise"))t=Math.max(t,.45);
    return t;
  }
  function range(g,hero,opp){
    const known=new Set(g.players[hero].hole.concat(g.board||[]).map(ck));
    const deck=Holdem.makeDeck().filter(c=>!known.has(ck(c)));
    const th=threshold(g,opp), out=[];
    for(let i=0;i<deck.length;i++)for(let j=i+1;j<deck.length;j++){
      const h=[deck[i],deck[j]]; if(window.HoldemAI&&HoldemAI.preflopStrength(h)<th)continue; out.push(h);
    }
    const w=out.length?1/out.length:0; return out.map(h=>({hole:h,weight:w}));
  }
  function state(g,hero,opp,hole){
    const h=g.players[hero],o=g.players[opp];
    return {hHole:h.hole,oHole:hole,board:g.board,pot:g.pot+g.players.reduce((s,p)=>s+p.bet,0),stackH:h.stack,stackO:o.stack,betH:h.bet,betO:o.bet,currentBet:g.currentBet,futureH:0,futureO:0,heroFold:false,oppFold:false,terminal:false,stage:0,maxTo:h.stack+h.bet,minTo:Math.max(g.bb,g.currentBet+Math.max(g.minRaise,g.bb))};
  }
  const toCall=(s,who)=>Math.max(0,s.currentBet-(who===0?s.betH:s.betO));
  function pay(s,who,x){s.pot+=x;if(who===0){s.futureH+=x;s.stackH-=x;s.betH+=x;}else{s.futureO+=x;s.stackO-=x;s.betO+=x;}}
  function payoff(s){
    if(s.heroFold)return -s.futureH;
    if(s.oppFold)return s.pot-s.futureH;
    const a=Holdem.bestHand(s.hHole.concat(s.board)),b=Holdem.bestHand(s.oHole.concat(s.board)),c=Holdem.compareRank(a,b);
    return c>0?s.pot-s.futureH:c<0?-s.futureH:s.pot/2-s.futureH;
  }
  function clone(s){return JSON.parse(JSON.stringify(s));}
  function heroActions(s){
    const out=[];
    if(toCall(s,0)>0)out.push({type:"fold"},{type:"call"});else out.push({type:"check"});
    if(s.maxTo>s.currentBet)out.push({type:"raise",amount:Math.min(s.maxTo,Math.max(s.minTo,s.currentBet+Math.round(s.pot*.5/10)*10))});
    return out;
  }
  function oppBet(s){return Math.min(s.stackO+s.betO,Math.max(s.minTo,Math.round(s.pot*.5/10)*10));}
  function oppProbs(s){
    const st=strength(s.oHole,s.board);
    if(toCall(s,1)>0){const fold=clamp(.55-st*.9,.05,.9);return [{type:"fold",p:fold},{type:"call",p:1-fold}];}
    const bet=clamp(.10+st*.65,.05,.85);return [{type:"check",p:1-bet},{type:"bet",p:bet,amount:oppBet(s)}];
  }
  function heroNode(s,action){
    const c=clone(s);
    if(action.type==="fold"){c.heroFold=true;c.terminal=true;return payoff(c);}
    if(action.type==="check"){c.stage=1;return oppNode(c);}
    if(action.type==="call"){pay(c,0,toCall(c,0));c.terminal=true;return payoff(c);}
    pay(c,0,Math.min(c.maxTo,Math.max(c.minTo,action.amount))-c.betH);c.currentBet=c.betH;c.stage=2;return oppNode(c);
  }
  function oppNode(s){
    let ev=0;
    for(const a of oppProbs(s)){
      const c=clone(s);
      if(a.type==="check"){c.terminal=true;ev+=a.p*payoff(c);}
      else if(a.type==="fold"){c.oppFold=true;c.terminal=true;ev+=a.p*payoff(c);}
      else if(a.type==="call"){pay(c,1,toCall(c,1));c.terminal=true;ev+=a.p*payoff(c);}
      else if(a.type==="bet"){pay(c,1,Math.min(c.stackO+c.betO,Math.max(c.minTo,a.amount))-c.betO);c.currentBet=c.betO;c.stage=3;ev+=a.p*heroRespond(c);}
    }
    return ev;
  }
  function heroRespond(s){
    // fixed, public-state response policy: call if the call is not more than pot
    const tc=toCall(s,0);
    const c=clone(s); if(tc<=Math.max(1,s.pot)){pay(c,0,tc);c.terminal=true;return payoff(c);} 
    c.heroFold=true;c.terminal=true;return payoff(c);
  }
  function actionEV(game, hero, opp, action) {
    const r = range(game, hero, opp); let ev = 0;
    for (const item of r) { const s = state(game, hero, opp, item.hole); ev += item.weight * heroNode(s, action); }
    return ev;
  }
  function solveTurn(game, hero, opp, opts) {
    // Enumerate opponent hand x river card; turn betting with river showdown.
    const known = new Set(game.players[hero].hole.concat(game.board || []).map(ck));
    const deck = Holdem.makeDeck().filter(c => !known.has(ck(c)));
    const th = threshold(game, opp);
    const worlds = [];
    for (let i = 0; i < deck.length; i++) for (let j = i + 1; j < deck.length; j++) {
      const hole = [deck[i], deck[j]];
      if (window.HoldemAI && HoldemAI.preflopStrength(hole) < th) continue;
      const rest = deck.filter((_, k) => k !== i && k !== j);
      for (const river of rest) {
        const g2 = JSON.parse(JSON.stringify(game));
        g2.board = game.board.concat([river]);
        worlds.push({ game: g2, hole, weight: 1 / (rest.length || 1) });
      }
    }
    if (!worlds.length) return solve(game, hero, opp, opts);
    // Normalize weights over opponent hands + rivers.
    let total = 0; for (const w of worlds) total += w.weight;
    const actions = heroActions(state(game, hero, opp, worlds[0].hole));
    const evals = [];
    for (const act of actions) {
      let ev = 0;
      for (const w of worlds) {
        const s = state(w.game, hero, opp, w.hole);
        ev += (w.weight / total) * heroNode(s, act);
      }
      evals.push({ action: act, ev });
    }
    const best = evals.reduce((a, b) => b.ev > a.ev ? b : a, evals[0]);
    return { action: best.action, ev: best.ev, evals, worlds: worlds.length };
  }
  function actionEVTurn(game, hero, opp, action) {
    const known = new Set(game.players[hero].hole.concat(game.board || []).map(ck));
    const deck = Holdem.makeDeck().filter(c => !known.has(ck(c)));
    const th = threshold(game, opp); let total = 0, ev = 0;
    for (let i = 0; i < deck.length; i++) for (let j = i + 1; j < deck.length; j++) {
      const hole = [deck[i], deck[j]];
      if (window.HoldemAI && HoldemAI.preflopStrength(hole) < th) continue;
      const rest = deck.filter((_, k) => k !== i && k !== j);
      for (const river of rest) {
        const g2 = JSON.parse(JSON.stringify(game)); g2.board = game.board.concat([river]);
        const s = state(g2, hero, opp, hole); ev += heroNode(s, action); total++;
      }
    }
    return total ? ev / total : 0;
  }
  function solve(game,hero,opp,opts){
    const r=range(game,hero,opp); const s0=state(game,hero,opp,r[0].hole);
    const acts=heroActions(s0); const evals=[];
    for(const act of acts){let ev=0;for(const item of r){const s=state(game,hero,opp,item.hole);ev+=item.weight*heroNode(s,act);}evals.push({action:act,ev});}
    const best=evals.reduce((a,b)=>b.ev>a.ev?b:a,evals[0]);
    return {action:best.action,ev:best.ev,evals,rangeSize:r.length};
  }
  window.HoldemExpectation={solve,actionEV,solveTurn,actionEVTurn,range,strength};
})();
