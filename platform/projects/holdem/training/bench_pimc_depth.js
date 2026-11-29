global.window=global; global.setTimeout=()=>0;
require('./engine.js'); require('./ai.js'); require('./pimc.js'); require('./cfr_river.js');
function testEV(base,action,heroSeat,worlds){let t=0,n=0;const start=base.players[heroSeat].stack;for(const w of worlds){const c=HoldemPIMC.cloneGame(w);if(!c.act(action))continue;t+=HoldemPIMC.rollout(c,heroSeat,start);n++;}return n?t/n:0;}
const depths=[1,2,4,8]; const stats=Object.fromEntries(depths.map(d=>[d,{n:0,diff:0,wins:0}]));
for(let h=0;h<20;h++){
 const g=new Holdem.Game({players:6,totalChips:60000,startingStack:10000,difficulties:{1:'medium',2:'medium',3:'medium',4:'medium',5:'medium'},sb:10,bb:20});g.start();
 let guard=0;
 while(!g._lastHandResult&&guard++<300){
  const actor=g.actor;if(actor<0)break;
  if(actor===0){
   const base=HoldemPIMC.cloneGame(g);const test=[];for(let i=0;i<12;i++)test.push(HoldemPIMC.sampleWorld(g,0));
   const baseline=HoldemPIMC.policyAction(g,0);const bev=testEV(base,baseline,0,test);
   for(const d of depths){const s=HoldemPIMC.search(g,0,{sims:d});const sev=testEV(base,s.action,0,test);stats[d].n++;stats[d].diff+=sev-bev;if(sev>bev)stats[d].wins++;}
  }
  let a=HoldemPIMC.policyAction(g,actor);if(!g.act(a)){const p=g.players[actor];const tc=Math.max(0,g.currentBet-p.bet);g.act(tc>0?{type:'call'}:{type:'check'});}
 }
}
for(const d of depths){const s=stats[d];console.log(d,{n:s.n,ev:(s.diff/s.n).toFixed(3),wins:s.wins,rate:(s.wins/s.n).toFixed(3)});}
