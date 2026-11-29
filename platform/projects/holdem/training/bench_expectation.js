global.window=global;global.setTimeout=()=>0;
require('./engine.js');require('./ai.js');require('./cfr.js');require('./expectation.js');
function rndState(seed){
 const g=new Holdem.Game({players:2,totalChips:20000,startingStack:10000,difficulties:{1:'medium'},sb:10,bb:20});g.start();
 const deck=Holdem.makeDeck();for(let i=deck.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[deck[i],deck[j]]=[deck[j],deck[i]];}
 g.board=deck.splice(0,5);g.players[0].hole=[deck.pop(),deck.pop()];g.players[1].hole=[deck.pop(),deck.pop()];
 g.street='river';g.actor=0;g.currentBet=100;g.pot=200;g.players[0].stack=9000;g.players[1].stack=9000;g.players[0].bet=100;g.players[1].bet=0;
 return g;
}
let states=0,expEV=0,cfrEV=0,expMs=0,cfrMs=0,wins=0;
for(let i=0;i<20;i++){const g=rndState(i);const t=Date.now();const e=HoldemExpectation.solve(g,0,1,{});expMs+=Date.now()-t;const t2=Date.now();const c=HoldemCFRSearch.solve(g,0,{iterations:2});cfrMs+=Date.now()-t2;const cev=HoldemExpectation.actionEV(g,0,1,c.action);expEV+=e.ev;cfrEV+=cev;states++;if(e.ev>cev)wins++;}
console.log({states,expEV:expEV/states,cfrEV:cfrEV/states,wins,expMs:expMs/states,cfrMs:cfrMs/states});
