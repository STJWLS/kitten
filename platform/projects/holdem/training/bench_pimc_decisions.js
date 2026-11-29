global.window=global; global.setTimeout=()=>0;
require('./engine.js'); require('./ai.js'); require('./pimc.js'); require('./cfr_river.js');
function testEV(base, action, heroSeat, testWorlds){
 let total=0,n=0; const start=base.players[heroSeat].stack;
 for(const w of testWorlds){ const c=HoldemPIMC.cloneGame(w); if(!c.act(action)) continue; total+=HoldemPIMC.rollout(c,heroSeat,start); n++; }
 return n?total/n:0;
}
let decisions=0, diffSum=0, searchWins=0;
const games=30;
for(let h=0;h<games;h++){
 const g=new Holdem.Game({players:6,totalChips:60000,startingStack:10000,difficulties:{1:'medium',2:'medium',3:'medium',4:'medium',5:'medium'},sb:10,bb:20}); g.start();
 let guard=0;
 while(!g._lastHandResult && guard++<300){
  const actor=g.actor; if(actor<0) break;
  if(actor===0){
   const base=HoldemPIMC.sampleWorld(g,0); // not used as base? actual state clone
   const actual=HoldemPIMC.cloneGame(g);
   const test=[]; for(let i=0;i<12;i++) test.push(HoldemPIMC.sampleWorld(g,0));
   const sres=HoldemPIMC.search(g,0,{sims:8});
   const baction=HoldemPIMC.policyAction(g,0);
   const sev=testEV(actual,sres.action,0,test), bev=testEV(actual,baction,0,test);
   diffSum+=sev-bev; decisions++; if(sev>bev)searchWins++;
  }
  let a = actor===0?HoldemPIMC.policyAction(g,actor):HoldemPIMC.policyAction(g,actor);
  if(!g.act(a)){const p=g.players[actor];const toCall=Math.max(0,g.currentBet-p.bet);g.act(toCall>0?{type:'call'}:{type:'check'});}
 }
}
console.log({decisions,diff:diffSum/decisions,searchWins,rate:searchWins/decisions});
