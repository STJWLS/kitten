/* All-street, multiway CFR+ search.
 *
 * A real-time Monte-Carlo CFR variant:
 *  - sample opponent holes and future board runouts;
 *  - hero enumerates legal actions, opponents follow a public-action heuristic;
 *  - maintain counterfactual regret matching for hero information sets;
 *  - choose root action from the average strategy.
 *
 * This replaces PIMC. It never reads real opponent holes.
 */
(function () {
  function key(c) { return c.r + c.s; }
  function shuffle(a) { for (let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]];} return a; }
  function clone(g) {
    const d = JSON.parse(JSON.stringify(g, (k,v)=>typeof v==="function"?undefined:v));
    const c = Object.create(Object.getPrototypeOf(g)); Object.assign(c, d);
    ["onUpdate","onLog","onHandLog","onGameOver","onAiAction","onHandResult","onHandStart","onChipMove","onRoundEnd"].forEach(k=>{c[k]=null;});
    return c;
  }
  function sampleWorld(g, heroSeat) {
    const c = clone(g);
    const known = new Set(c.players[heroSeat].hole.concat(c.board||[]).map(key));
    const deck = Holdem.makeDeck().filter(x=>!known.has(key(x)));
    shuffle(deck);
    for (const p of c.players) {
      if (p.seat === heroSeat) continue;
      if (p.folded) { p.hole = []; continue; }
      const th = threshold(c, p.seat);
      let hole = null;
      for (let a=0;a<20;a++) {
        const i=Math.floor(Math.random()*deck.length), j=Math.floor(Math.random()*(deck.length-1)); const jj=j>=i?j+1:j;
        const h=[deck[i],deck[jj]];
        if (!window.HoldemAI || HoldemAI.preflopStrength(h)>=th) { hole=h; [i,jj].sort((x,y)=>y-x).forEach(x=>deck.splice(x,1)); break; }
      }
      if (!hole) hole=[deck.pop(),deck.pop()];
      p.hole=hole;
    }
    c.deck=deck; return c;
  }
  function threshold(g, seat) {
    if (!window.HoldemAI) return 0;
    const acts=(g.history||[]).filter(a=>a.seat===seat); let t=0;
    if (acts.some(a=>a.street==="preflop"&&a.type==="raise")) t=.58;
    else if (acts.some(a=>a.street==="preflop"&&a.type==="call")) t=.30;
    if (acts.some(a=>a.street!=="preflop"&&a.type==="raise")) t=Math.max(t,.45);
    return t;
  }
  function strength(h, b) {
    if (window.HoldemAI) return b&&b.length>=3?HoldemAI.postflopStrength(h,b):HoldemAI.preflopStrength(h);
    const v=h.map(c=>c.v), hi=Math.max(...v),lo=Math.min(...v); return Math.max(0,Math.min(1,(hi+lo)/28+(hi===lo?.4:0)));
  }
  function policyAction(g, seat) {
    const p=g.players[seat], toCall=Math.max(0,g.currentBet-p.bet), s=strength(p.hole,g.board);
    const canRaise=g.maxRaiseTo(seat)>g.currentBet && g.maxRaiseTo(seat)>=g.minRaiseTo();
    if (toCall>0) {
      if (canRaise && s>.68 && Math.random()<.35) return {type:"raise",amount:g.minRaiseTo()};
      if (s>.30) return {type:"call"}; return {type:"fold"};
    }
    if (canRaise && s>.58 && Math.random()<.45) return {type:"raise",amount:g.minRaiseTo()};
    return {type:"check"};
  }
  function legalActions(g) {
    const p=g.players[g.actor], toCall=Math.max(0,g.currentBet-p.bet), out=[];
    if (toCall>0) out.push({type:"fold"},{type:"call"}); else out.push({type:"check"});
    const max=g.maxRaiseTo(g.actor), min=g.minRaiseTo();
    if (max>g.currentBet && max>=min) {
      const pot=g.pot+g.players.reduce((s,x)=>s+x.bet,0);
      const targets=[min,g.currentBet+Math.round(pot*.5/10)*10];
      for (const t of targets) { const a=Math.min(max,Math.max(min,Math.round(t/10)*10)); if(a>g.currentBet) out.push({type:"raise",amount:a}); }
    }
    const seen=new Set(); return out.filter(a=>{const k=a.type+":"+(a.amount||0);if(seen.has(k))return false;seen.add(k);return true;});
  }
  function terminal(g) { return !!(g._lastHandResult || g.street==="ended" || g.street==="showdown"); }
  function utility(g, heroSeat, startStack) { return (g.players[heroSeat].stack - startStack) / Math.max(1,g.bb); }

  function solve(game, heroSeat, opts) {
    const o=opts||{}; const iters=Math.max(1,o.iterations||8);
    const regrets=new Map(), strat=new Map();
    const rootHist="";
    function stratFor(k,n){const r=regrets.get(k)||Array(n).fill(0);let pos=0;for(const x of r)if(x>0)pos+=x;return pos?r.map(x=>x>0?x/pos:0):Array(n).fill(1/n);}
    function traverse(g, history, startStack) {
      if (terminal(g)) return utility(g, heroSeat, startStack);
      const actor=g.actor; if(actor<0) return utility(g, heroSeat, startStack);
      if (actor === heroSeat) {
        const acts=legalActions(g); const k=g.street+"|"+g.board.length+"|"+history;
        const strategy=stratFor(k,acts.length);
        const vals=[];
        for(let i=0;i<acts.length;i++){
          const w=clone(g); if(!w.act(acts[i])) { vals.push(0); continue; }
          vals.push(traverse(w, history+"H"+acts[i].type+":"+(acts[i].amount||0)+"|", startStack));
        }
        const node=vals.reduce((s,v,i)=>s+strategy[i]*v,0);
        let R=regrets.get(k); if(!R){R=Array(acts.length).fill(0);regrets.set(k,R);}
        let S=strat.get(k); if(!S){S=Array(acts.length).fill(0);strat.set(k,S);}
        for(let i=0;i<acts.length;i++){R[i]=Math.max(0,R[i]+vals[i]-node);S[i]+=strategy[i];}
        return node;
      }
      const a=policyAction(g,actor); const w=clone(g);
      if(!w.act(a)) { const p=w.players[actor],tc=Math.max(0,w.currentBet-p.bet); w.act(tc>0?{type:"call"}:{type:"check"}); }
      return traverse(w, history+"O"+a.type+":"+(a.amount||0)+"|", startStack);
    }
    const startStack=game.players[heroSeat].stack;
    for(let it=0;it<iters;it++){
      const w=sampleWorld(game,heroSeat);
      // chance board/opponent sampling; root hero
      traverse(w, rootHist, startStack);
    }
    const rootActs=legalActions(game);
    const rootKey=game.street+"|"+game.board.length+"|";
    const S=strat.get(rootKey)||Array(rootActs.length).fill(1/rootActs.length); const sum=S.reduce((a,b)=>a+b,0);
    let best=0; for(let i=1;i<S.length;i++) if(S[i]>S[best]) best=i;
    return {action:rootActs[best], strategy:S.map(x=>x/sum), actions:rootActs, iterations:iters};
  }
  window.HoldemCFRSearch={solve, sampleWorld, clone, legalActions, policyAction};
})();
