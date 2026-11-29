global.window = global;
global.setTimeout = () => 0;
require('./engine.js');
require('./ai.js');
require('./pimc.js'); require('./cfr_river.js');
function play(useSearch, sims, hands) {
  let total = 0;
  for (let h = 0; h < hands; h++) {
    const g = new Holdem.Game({players:6,totalChips:60000,startingStack:10000,difficulties:{1:'medium',2:'medium',3:'medium',4:'medium',5:'medium'},sb:10,bb:20});
    g.start();
    const start = g.players[0].stack;
    let guard = 0;
    while (!g._lastHandResult && guard++ < 300) {
      const actor = g.actor; if (actor < 0) break;
      let a;
      if (actor === 0 && useSearch) a = HoldemPIMC.search(g, 0, {sims}).action;
      else a = HoldemPIMC.policyAction(g, actor);
      if (!g.act(a)) {
        const p = g.players[actor]; const toCall = Math.max(0, g.currentBet - p.bet);
        g.act(toCall > 0 ? {type:'call'} : {type:'check'});
      }
    }
    total += (g.players[0].stack - start) / g.bb;
  }
  return total / hands;
}
const n = 80;
console.log('heuristic', play(false,0,n));
for (const s of [4,8]) console.log('pimc',s, play(true,s,n));
