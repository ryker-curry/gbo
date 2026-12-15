"""
GBO -- Running Game Replay component (Dec 12 2026, Ryker).

Animated, to-scale, top-down replay of steals, catcher throwdowns, catcher
back-picks and pitcher pickoffs: the defense clock (time to plate / move +
exchange + throw) racing the runner clock (jump or read + run), the result,
and where the throw arrived. Prototype approved Dec 12 2026 (artifact "GBO
Running Game Replay"). Plays come from analytics/run_game_plays.py -- only
fully timed plays (no estimates).

Used on the Running Game page and as a section on both Game Breakdowns.
RUN_REPLAY_CSS / RUN_REPLAY_JS are added once in app.py's page head.
"""

import json
import uuid

from shiny import ui


def replay_ui(plays, caption=None, empty="No fully timed plays here yet."):
    if not plays:
        return ui.p(empty, class_="text-muted small")
    dom = "gbo-rr-" + uuid.uuid4().hex[:10]
    data = json.dumps(plays, separators=(",", ":"), default=str).replace("</", "<\\/")
    return ui.div(
        ui.tags.script(ui.HTML(data), type="application/json", id=dom + "-data"),
        ui.div(id=dom, class_="gbo-rr", tabindex="0"),
        ui.p(caption, class_="text-muted small", style="margin-top:6px;") if caption else None,
        ui.tags.script(f"window.gboRunReplay && gboRunReplay.mount('{dom}');"),
    )


RUN_REPLAY_CSS = r"""
.gbo-rr{--rr-panel:#1d1b1a;--rr-line:#2e2a28;--rr-ink:#FFFDE5;--rr-mut:#a8a294;background:#161514;border:1px solid var(--rr-line);border-radius:12px;padding:10px;color:var(--rr-ink)}
.gbo-rr *{box-sizing:border-box;min-width:0}
.gbo-rr .rr-head{display:flex;justify-content:flex-end;margin-bottom:8px}
.gbo-rr .rr-chips{display:flex;gap:6px;flex-wrap:wrap}
.gbo-rr button{background:var(--rr-panel);color:var(--rr-ink);border:1px solid #3a3532;border-radius:999px;padding:6px 12px;font-size:.8rem;cursor:pointer;min-height:38px}
.gbo-rr button.on{background:#BF1E2D;border-color:#BF1E2D}
.gbo-rr .rr-grid{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:10px;align-items:start}
@media(max-width:860px){.gbo-rr .rr-grid{grid-template-columns:minmax(0,1fr)}}
.gbo-rr .rr-card{background:var(--rr-panel);border:1px solid var(--rr-line);border-radius:10px;padding:8px}
.gbo-rr canvas{display:block;width:100%;height:auto}
.gbo-rr .rr-title{font-weight:700;font-size:1rem;margin:0 0 2px}
.gbo-rr .rr-meta{color:var(--rr-mut);font-size:.8rem}
.gbo-rr .rr-bar{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:8px}
.gbo-rr .rr-bar .t{margin-left:auto;font-variant-numeric:tabular-nums;color:var(--rr-mut);font-size:.8rem}
.gbo-rr .rr-clk h3{font-size:.7rem;letter-spacing:.06em;text-transform:uppercase;color:var(--rr-mut);margin:12px 0 4px;font-weight:700}
.gbo-rr .rr-row{display:grid;grid-template-columns:84px minmax(0,1fr) 56px;gap:8px;align-items:center;margin:6px 0}
.gbo-rr .rr-lbl{font-size:.8rem;color:var(--rr-mut)}
.gbo-rr .rr-num{font-variant-numeric:tabular-nums;text-align:right;font-weight:700}
.gbo-rr .rr-track{position:relative;height:24px;background:#141312;border:1px solid var(--rr-line);border-radius:6px;overflow:hidden}
.gbo-rr .rr-seg{position:absolute;top:0;bottom:0;display:flex;align-items:center;justify-content:center;font-size:.66rem;color:#141312;font-weight:700;white-space:nowrap;overflow:hidden}
.gbo-rr .rr-key{display:flex;flex-wrap:wrap;gap:2px 12px;margin:-2px 0 8px 92px;font-size:.72rem;color:var(--rr-mut);font-variant-numeric:tabular-nums}
.gbo-rr .rr-key i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;vertical-align:-1px}
@media (max-width:520px){.gbo-rr .rr-key{margin-left:0}}
.gbo-rr .rr-cursor{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--rr-ink)}
.gbo-rr .rr-result{font-size:1.7rem;font-weight:800;line-height:1.1;margin:8px 0 2px}
.gbo-rr .rr-result.out{color:#8fd18b}.gbo-rr .rr-result.safe{color:#e0525e}
.gbo-rr .rr-parts{font-size:.8rem;color:var(--rr-mut);line-height:1.55}.gbo-rr .rr-parts b{color:var(--rr-ink)}
.gbo-rr .rr-list{margin-top:10px;border:1px solid var(--rr-line);border-radius:10px;overflow:hidden;max-height:360px;overflow-y:auto}
.gbo-rr .rr-list button{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;width:100%;text-align:left;border:0;border-bottom:1px solid var(--rr-line);border-radius:0;padding:9px 12px;min-height:44px}
.gbo-rr .rr-list button.on{background:#3a1a1d}
.gbo-rr .rr-list small{color:var(--rr-mut)}
.gbo-rr .rr-tag{font-size:.72rem;font-weight:700;padding:2px 8px;border-radius:999px;align-self:center}
.gbo-rr .rr-tag.out{background:rgba(143,209,139,.15);color:#8fd18b}.gbo-rr .rr-tag.safe{background:rgba(224,82,94,.15);color:#e0525e}.gbo-rr .rr-tag.td{background:rgba(127,183,230,.15);color:#7fb7e6}
@media (prefers-reduced-motion:reduce){.gbo-rr *{transition:none!important}}
"""

RUN_REPLAY_JS = r"""
(function(){
if(window.gboRunReplay) return;
function mount(id){
const root=document.getElementById(id); if(!root||root.dataset.mounted) return;
let PLAYS; try{PLAYS=JSON.parse(document.getElementById(id+'-data').textContent);}catch(e){return;}
if(!PLAYS.length) return; root.dataset.mounted='1';
root.innerHTML=`<div class="rr-head"><div class="rr-chips" data-id="chips"></div></div>
<div class="rr-grid">
  <div class="rr-card"><p class="rr-title" data-id="ptitle"></p><div class="rr-meta" data-id="pmeta"></div>
    <canvas data-id="field" width="1100" height="900" aria-label="Top-down field replay"></canvas>
    <div class="rr-bar"><button type="button" data-id="play" class="on">Pause</button><button type="button" data-id="prev">Prev play</button><button type="button" data-id="next">Next play</button><span data-id="speeds"></span><span class="t" data-id="tnow">0.00 s</span></div></div>
  <div class="rr-card"><div class="rr-meta" data-id="clkstart"></div><div class="rr-result" data-id="result"></div><div class="rr-parts" data-id="parts"></div><div class="rr-clk" data-id="clocks"></div><div data-id="arrival"></div></div>
</div>
<div class="rr-list" data-id="list"></div>`;

{
const BASE=90, H=BASE/Math.SQRT2, HOME=[0,0], FIRST=[H,H], SECOND=[0,2*H], THIRD=[-H,H], MOUND=[0,60.5];

const TYPES={all:'All plays',steal:'Steals',throwdown:'Throwdowns',ppick:'Pitcher pickoffs',pickoff:'Catcher back-picks'};
const $=id=>root.querySelector('[data-id="'+id+'"]');
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lerp=(a,b,f)=>a+(b-a)*f, P=(a,b,f)=>[lerp(a[0],b[0],f),lerp(a[1],b[1],f)], dist=(a,b)=>Math.hypot(b[0]-a[0],b[1]-a[1]);
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));

// runner: exponential acceleration (same model as analytics/play_race.py), solved to cover D in T
function metaOf(p){const bits=[];if(p.inning)bits.push('Inn '+p.inning);if(p.game)bits.push(p.game);if(p.runner)bits.push('Runner: '+p.runner);if(p.catcher&&p.type!=='ppick')bits.push('Catcher: '+p.catcher);if(p.pitcher&&p.type!=='throwdown')bits.push('Pitcher: '+p.pitcher);return bits.join(' · ');}
const TAU=.75;
function runPos(D,T,t){ if(t<=0) return 0; const vmax=D/(T-TAU*(1-Math.exp(-T/TAU))); return Math.min(D, vmax*(t-TAU*(1-Math.exp(-t/TAU)))); }

/* build a play into: defense clock parts, runner clock parts, and position functions */
function build(p){
  if(p.type==='steal'){
    const from=p.to===2?FIRST:SECOND, bag=p.to===2?SECOND:THIRD, dir=[(bag[0]-from[0])/BASE,(bag[1]-from[1])/BASE];
    const start=[from[0]+dir[0]*p.lead,from[1]+dir[1]*p.lead], D=BASE-p.lead;
    const flight=.42, tRel=p.ttp-flight, tCatch=p.ttp, tCRel=tCatch+p.transfer, tBag=tCRel+p.throw, tRun=p.jump+p.rtime;
    const cover=p.to===2?[SECOND[0]-2,SECOND[1]-3]:[THIRD[0]+3,THIRD[1]+1];
    const coverFrom=p.to===2?[-28,138]:[-62,92];
    return {kind:'steal',end:Math.max(tBag,tRun)+.8,
      dParts:[['Time to plate',p.ttp,'#e9c46a'],['Exchange',p.transfer,'#e0525e'],['Throw',p.throw,'#BF1E2D']],
      rParts:[[p.jump>=0?'Jump':'Early break',Math.abs(p.jump),'#7fb7e6'],['Run',p.rtime,'#4f8fc4']],
      dTotal:tBag, rTotal:tRun, dLabel:'Defense', rLabel:'Runner', bag,
      startLabel:'Clock starts at the pitcher\'s first move.',
      runner:t=>{const s=runPos(D,p.rtime,t-p.jump);return [start[0]+dir[0]*s,start[1]+dir[1]*s];},
      ball:t=>{ if(t<tRel) return null; if(t<tCatch) return {pos:P([1.2,57],[0,1.2],(t-tRel)/flight),h:6-3*(t-tRel)/flight};
               if(t<tCRel) return {pos:[0,-1.5],h:3}; if(t<tBag){const f=(t-tCRel)/p.throw;return {pos:P([0,-.5],cover,f),h:6+10*Math.sin(Math.PI*f)};} return {pos:cover,h:2};},
      fielders:t=>[['P',t<tRel?MOUND:[1.2,58]],['C',t<tCatch?[0,-3]:[0,-.5]],[p.to===2?'SS':'3B',P(coverFrom,cover,clamp((t-.9)/(tBag-1.05),0,1))],
                   ['2B',p.to===2?[30,136]:[30,136]],['1B',[FIRST[0]-2,FIRST[1]+4]],[p.to===2?'3B':'SS',p.to===2?[-66,90]:[-34,136]]],
      marks:[[tCatch,[22,-6],`Time to plate ${p.ttp.toFixed(2)}`],[tCRel,[-36,10],`Exchange ${p.transfer.toFixed(2)}`],[tBag,[bag[0]+(p.to===2?-36:-12),bag[1]+14],`Ball at ${p.to===2?'2nd':'3rd'} ${tBag.toFixed(2)}`],
             [tRun,[bag[0]+(p.to===2?34:10),bag[1]-12],`Runner ${tRun.toFixed(2)}`]],
      parts:`Pop time <b>${(p.transfer+p.throw).toFixed(2)} s</b> (exchange ${p.transfer.toFixed(2)} + throw ${p.throw.toFixed(2)}) · Time to plate <b>${p.ttp.toFixed(2)} s</b><br>Runner <b>${p.rtime.toFixed(2)} s</b> first move to bag · ${p.jump>=0?'jump':'broke early by'} ${Math.abs(p.jump).toFixed(2)} s · ${p.lead_tracked?`lead <b>${(+p.lead).toFixed(1)} ft</b>${p.lead_rel!=null?` (${(+p.lead_rel).toFixed(1)} ft at release)`:''}`:`lead not tracked (drawn at ${p.lead} ft)`}`};
  }
  if(p.type==='throwdown'){
    const to3=p.to===3, bag=to3?THIRD:SECOND, cover=to3?[THIRD[0]+3,THIRD[1]+1]:[SECOND[0]-2,SECOND[1]-3], tRel=p.transfer, tBag=p.transfer+p.throw;
    return {kind:'throwdown',end:tBag+.8,dParts:[['Exchange',p.transfer,'#e0525e'],['Throw',p.throw,'#BF1E2D']],rParts:null,dTotal:tBag,rTotal:null,dLabel:'Pop time',bag,
      startLabel:'Clock starts when the ball hits his mitt.',
      runner:null, ball:t=>t<tRel?{pos:[0,-1.5],h:3}:(t<tBag?{pos:P([0,-.5],cover,(t-tRel)/p.throw),h:6+10*Math.sin(Math.PI*(t-tRel)/p.throw)}:{pos:cover,h:2}),
      fielders:t=>[['C',t<.2?[0,-3]:[0,-.5]],[to3?'3B':'SS',cover],['2B',[30,136]]],
      marks:[[tRel,[-34,10],`Exchange ${p.transfer.toFixed(2)}`],[tBag,[bag[0]+(to3?-12:-36),bag[1]+14],`Pop ${tBag.toFixed(2)}`]],
      parts:`Pop time <b>${tBag.toFixed(2)} s</b> · exchange ${p.transfer.toFixed(2)} + throw ${p.throw.toFixed(2)}<br>A 2.00 pop or better is the usual college benchmark for a throw to 2nd.`};
  }
  if(p.type==='ppick'){
    const dir=[(FIRST[0]-SECOND[0])/BASE,(FIRST[1]-SECOND[1])/BASE], start=[FIRST[0]-dir[0]*p.lead,FIRST[1]-dir[1]*p.lead];
    const tRel=p.move, tBag=p.move+p.throw, tBack=p.react+p.rtime, cover=[FIRST[0]+1,FIRST[1]-1], rel=[3.5,59.5];
    return {kind:'ppick',end:Math.max(tBag,tBack)+.8,
      dParts:[['Move to release',p.move,'#e9c46a'],['Throw',p.throw,'#BF1E2D']],
      rParts:[['Reads it',p.react,'#7fb7e6'],['Back to bag',p.rtime,'#4f8fc4']],dTotal:tBag,rTotal:tBack,dLabel:'Pitcher',rLabel:'Runner',bag:FIRST,
      startLabel:'Clock starts at the pitcher\'s first move toward first.',
      runner:t=>{ if(t<p.react) return start; const D=p.lead+2.86, s=Math.min(D,D*clamp((t-p.react)/p.rtime,0,1)**.8); return [start[0]+dir[0]*s,start[1]+dir[1]*s];},
      ball:t=>{ if(t<tRel) return null; if(t<tBag){const f=(t-tRel)/p.throw;return {pos:P(rel,cover,f),h:5+3*Math.sin(Math.PI*f)};} return {pos:cover,h:2};},
      fielders:t=>[['P',t<tRel?MOUND:P(MOUND,rel,clamp(t/tRel,0,1))],['C',[0,-3]],['1B',cover],['2B',[30,136]],['SS',[-34,136]],['3B',[-66,90]]],
      marks:[[tRel,[34,70],`Release ${p.move.toFixed(2)}`],[tBag,[FIRST[0]+30,FIRST[1]+10],`Ball at 1st ${tBag.toFixed(2)}`],[tBack,[FIRST[0]+30,FIRST[1]-8],`Runner back ${tBack.toFixed(2)}`]],
      parts:`Pitcher: move to release <b>${p.move.toFixed(2)} s</b> + throw ${p.throw.toFixed(2)} s = ${tBag.toFixed(2)} s · Runner <b>${(+p.lead).toFixed(1)} ft</b> lead${p.lead_tracked?'':' (standard, not tracked)'}, read it at ${p.react.toFixed(2)} s, back in ${p.rtime.toFixed(2)} s`};
  }
  // catcher back-pick at 1st: pitch, catch, quick throw to 1B vs runner diving back from his secondary lead
  const dir=[(FIRST[0]-SECOND[0])/BASE,(FIRST[1]-SECOND[1])/BASE], start=[FIRST[0]-dir[0]*p.lead,FIRST[1]-dir[1]*p.lead];
  const flight=.42, tRel=p.ttp-flight, tCatch=p.ttp, tCRel=tCatch+p.transfer, tBag=tCRel+p.throw, tBack=p.react+p.rtime, cover=[FIRST[0]-1,FIRST[1]+1];
  return {kind:'pickoff',end:Math.max(tBag,tBack)+.8,
    dParts:[['Pitch to mitt',p.ttp,'#e9c46a'],['Exchange',p.transfer,'#e0525e'],['Throw',p.throw,'#BF1E2D']],
    rParts:[['Reads it',p.react,'#7fb7e6'],['Back to bag',p.rtime,'#4f8fc4']],dTotal:tBag,rTotal:tBack,dLabel:'Defense',rLabel:'Runner',bag:FIRST,
    startLabel:'Clock starts at the pitcher\'s first move.',
    runner:t=>{const drift=Math.min(t,1.3)*2.2, base=[start[0]-dir[0]*drift,start[1]-dir[1]*drift];
      if(t<p.react) return base; const D=p.lead+2.86, s=Math.min(D,D*clamp((t-p.react)/p.rtime,0,1)**.8); return [base[0]+dir[0]*s,base[1]+dir[1]*s];},
    ball:t=>{ if(t<tRel) return null; if(t<tCatch) return {pos:P([1.2,57],[0,1.2],(t-tRel)/flight),h:6-3*(t-tRel)/flight};
             if(t<tCRel) return {pos:[0,-1.5],h:3}; if(t<tBag){const f=(t-tCRel)/p.throw;return {pos:P([0,-.5],cover,f),h:5+5*Math.sin(Math.PI*f)};} return {pos:cover,h:2};},
    fielders:t=>[['P',t<tRel?MOUND:[1.2,58]],['C',t<tCatch?[0,-3]:[0,-.5]],['1B',P([FIRST[0]+6,FIRST[1]+14],cover,clamp((t-tCatch+.3)/.6,0,1))],['2B',[30,136]],['SS',[-34,136]],['3B',[-66,90]]],
    marks:[[tCatch,[22,-6],`Pitch in mitt ${p.ttp.toFixed(2)}`],[tBag,[FIRST[0]+30,FIRST[1]+10],`Ball at 1st ${tBag.toFixed(2)}`],[tBack,[FIRST[0]+30,FIRST[1]-8],`Runner back ${tBack.toFixed(2)}`]],
    parts:`Catcher: exchange <b>${p.transfer.toFixed(2)} s</b> + throw ${p.throw.toFixed(2)} s · Runner <b>${(+p.lead).toFixed(1)} ft</b> ${p.lead_tracked?'lead':'secondary lead (standard, not tracked)'}, read it at ${p.react.toFixed(2)} s, back in ${p.rtime.toFixed(2)} s`};
}

/* ---------- field drawing ---------- */
const cv=$('field'), c=cv.getContext('2d');
const VIEW={x0:-118,x1:118,y0:-22,y1:172};
function S(pt){const W=cv.width,Hh=cv.height, sx=W/(VIEW.x1-VIEW.x0), sy=Hh/(VIEW.y1-VIEW.y0), s=Math.min(sx,sy);
  const ox=(W-(VIEW.x1-VIEW.x0)*s)/2; return [ox+(pt[0]-VIEW.x0)*s, Hh-(pt[1]-VIEW.y0)*s, s];}
function field(){
  const W=cv.width,Hh=cv.height; c.fillStyle='#1d3a24'; c.fillRect(0,0,W,Hh);
  // grass stripes
  for(let i=0;i<14;i++){c.fillStyle=i%2?'#1f3f27':'#1b3622';const a=S([VIEW.x0,VIEW.y0+i*14]),b=S([VIEW.x1,VIEW.y0+(i+1)*14]);c.fillRect(0,b[1],W,a[1]-b[1]);}
  // infield dirt arc + diamond grass
  const hp=S(HOME), s=hp[2];
  c.fillStyle='#8a5a3c'; c.beginPath(); c.moveTo(...S([-H-12,H-12]).slice(0,2));
  c.arc(...S(MOUND).slice(0,2),95*s,Math.PI*1.17,Math.PI*1.83+.0,false); c.lineTo(...S([H+12,H-12]).slice(0,2)); c.lineTo(...S([0,-14]).slice(0,2)); c.closePath(); c.fill();
  c.fillStyle='#24502f'; c.beginPath(); [[0,9],[H-8,H],[0,2*H-9],[-H+8,H]].forEach((q,i)=>{const p=S(q);i?c.lineTo(p[0],p[1]):c.moveTo(p[0],p[1]);}); c.closePath(); c.fill();
  // lines
  c.strokeStyle='rgba(255,253,229,.85)'; c.lineWidth=2;
  for(const end of [[118,118],[-118,118]]){const a=S(HOME),b=S(end);c.beginPath();c.moveTo(a[0],a[1]);c.lineTo(b[0],b[1]);c.stroke();}
  // mound + plate + bases
  c.fillStyle='#93613f'; const m=S(MOUND); c.beginPath(); c.arc(m[0],m[1],9*s,0,Math.PI*2); c.fill();
  c.fillStyle='#e8e2cc'; c.fillRect(m[0]-1*s,m[1]-.25*s,2*s,.5*s);
  for(const b of [FIRST,SECOND,THIRD]){const q=S(b);c.save();c.translate(q[0],q[1]);c.rotate(Math.PI/4);c.fillRect(-1.25*s,-1.25*s,2.5*s,2.5*s);c.restore();}
  const pl=[[-.71,0],[.71,0],[.71,-.71],[0,-1.42],[-.71,-.71]].map(S); c.beginPath(); pl.forEach((q,i)=>i?c.lineTo(q[0],q[1]):c.moveTo(q[0],q[1])); c.closePath(); c.fill();
  return s;
}
function dot(pt,r,fill,label,stroke){const q=S(pt);c.beginPath();c.arc(q[0],q[1],r,0,Math.PI*2);c.fillStyle=fill;c.fill();if(stroke){c.lineWidth=2;c.strokeStyle=stroke;c.stroke();}
  if(label){c.fillStyle='#141312';c.font='700 15px system-ui,sans-serif';c.textAlign='center';c.textBaseline='middle';c.fillText(label,q[0],q[1]+1);}}
function draw(B,p,t){
  const s=field();
  // runner path so far
  if(B.runner){c.strokeStyle='rgba(127,183,230,.55)';c.lineWidth=3;c.setLineDash([8,6]);c.beginPath();
    for(let k=0;k<=40;k++){const q=S(B.runner(t*k/40));k?c.lineTo(q[0],q[1]):c.moveTo(q[0],q[1]);}c.stroke();c.setLineDash([]);}
  for(const [lab,pt] of B.fielders(t)) dot(pt,15,'#FFFDE5',lab,'#BF1E2D');
  if(B.runner) dot(B.runner(t),16,'#7fb7e6',p.ours?'PSU':'R','#141312');
  // ball + shadow
  const b=B.ball(t); if(b){const q=S(b.pos),lift=b.h*s*.35;c.fillStyle='rgba(0,0,0,.35)';c.beginPath();c.ellipse(q[0],q[1],6,3,0,0,Math.PI*2);c.fill();
    c.fillStyle='#FFFDE5';c.shadowColor='#FFFDE5';c.shadowBlur=10;c.beginPath();c.arc(q[0],q[1]-lift,6,0,Math.PI*2);c.fill();c.shadowBlur=0;}
  // marks
  c.font='600 17px system-ui,sans-serif';c.textBaseline='alphabetic';
  for(const [mt,pt,txt] of B.marks){ if(t<mt) continue; const q=S(pt); c.textAlign='center';
    const w=c.measureText(txt).width+14; c.fillStyle='rgba(20,19,18,.82)'; c.fillRect(q[0]-w/2,q[1]-17,w,24); c.fillStyle='#FFFDE5'; c.fillText(txt,q[0],q[1]);}
  // result at the bag once both are in
  const done=t>=Math.max(B.dTotal,B.rTotal||0)+.05;
  if(done&&B.rTotal!=null){const q=S(B.bag),out=B.rTotal>B.dTotal;c.font='800 30px system-ui,sans-serif';c.textAlign='center';
    c.fillStyle=(p.ours?!out:out)?'#8fd18b':'#e0525e';c.fillText(out?'OUT':'SAFE',q[0],q[1]-34);}
}

/* ---------- clocks ---------- */
function clocks(B,t){
  const max=Math.max(B.dTotal,B.rTotal||0)*1.06;
  const row=(label,parts,total)=>{let x=0;const segs=parts.map(([l,v,col])=>{const w=v/max*100,h=`<div class="rr-seg" style="left:${x}%;width:${w}%;background:${col}" title="${esc(l)} ${v.toFixed(2)} s"></div>`;x+=w;return h;}).join('');
    const key=`<div class="rr-key">${parts.map(([l,v,col])=>`<span><i style="background:${col}"></i>${esc(l)} ${v.toFixed(2)}</span>`).join('')}</div>`;
    const shown=Math.min(t,total);return `<div class="rr-row"><div class="rr-lbl">${esc(label)}</div><div class="rr-track">${segs}<div style="position:absolute;top:0;bottom:0;left:${shown/max*100}%;right:0;background:rgba(20,19,18,.72)"></div><div class="rr-cursor" style="left:${Math.min(t,max)/max*100}%"></div></div><div class="rr-num">${(t>=total?total:shown).toFixed(2)}</div></div>`+key;};
  let h=`<h3>Clocks</h3>`+row(B.dLabel,B.dParts,B.dTotal);
  if(B.rParts) h+=row(B.rLabel,B.rParts,B.rTotal);
  $('clocks').innerHTML=h;
}

/* ---------- state ---------- */
let filter='all', list=PLAYS, idx=0, B=build(PLAYS[0]), t0=performance.now(), playing=true, speed=.5, tPause=0;
const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
if(reduce){playing=false;}
const cur=()=>playing?Math.min(((performance.now()-t0)/1000*speed)%(B.end+1.2),B.end):tPause;
function pick(i){
  idx=(i+list.length)%list.length; const p=list[idx]; B=build(p); t0=performance.now(); tPause=reduce?B.end:0;
  $('ptitle').textContent=p.title; $('pmeta').textContent=metaOf(p);
  $('clkstart').textContent=B.startLabel;
  if(B.rTotal!=null){const m=B.rTotal-B.dTotal, out=p.result?p.result==='out':m>0, good=p.ours?!out:out, clk=m>0?`ball beat him by ${m.toFixed(2)} s`:`he beat the ball by ${(-m).toFixed(2)} s`, called=p.result&&((p.result==='out')!==(m>0)); $('result').className='rr-result '+(good?'out':'safe'); $('result').textContent=`${out?'Out':'Safe'}`; $('parts').dataset.clk=`Clocks: ${clk}${called?' (called '+p.result+')':''}`;}
  else {$('result').className='rr-result'; $('result').textContent=`Pop time ${B.dTotal.toFixed(2)} s`;}
  $('parts').innerHTML=(B.rTotal!=null?`<b>${esc($('parts').dataset.clk||'')}</b><br>`:'')+B.parts; arrival(p);
  renderList();
}
const SIDES=['runner side','on line','away side'], HEIGHTS=['high','chest','tag height','short hop','in dirt'];
function arrival(p){
  if(!p.arr){ $('arrival').innerHTML=''; return; }
  const [side,height]=p.arr, base=(p.type==='steal'||p.type==='throwdown')?(p.to===3?'3rd':'2nd'):'1st';
  const W=350,GW=270,Hh=210,cw=GW/3,ch=150/5, si=SIDES.indexOf(side), hi=HEIGHTS.indexOf(height);
  let g=`<svg viewBox="0 0 ${W} ${Hh}" width="100%" style="max-width:380px;display:block" role="img" aria-label="Throw arrived ${esc(side)}, ${esc(height)}">`;
  for(let r=0;r<5;r++)for(let k=0;k<3;k++){const on=r===hi&&k===si;g+=`<rect x="${k*cw+1}" y="${r*ch+1}" width="${cw-2}" height="${ch-2}" rx="4" fill="${on?'#BF1E2D':(r===2&&k===1?'#2c3a2c':'#1b1918')}" stroke="#3a3532"/>`;}
  HEIGHTS.forEach((h,r)=>g+=`<text x="${GW+6}" y="${r*ch+ch/2+4}" fill="#8d877b" font-size="11" text-anchor="start">${h}</text>`);
  g+=`<rect x="${GW/2-22}" y="${150+8}" width="44" height="12" fill="#e8e2cc" rx="2"/><text x="${GW/2}" y="${Hh-10}" fill="#a8a294" font-size="11" text-anchor="middle">${base} base</text>`;
  g+=`<text x="${cw/2}" y="${Hh-10}" fill="#a8a294" font-size="11" text-anchor="middle">runner side</text><text x="${GW-cw/2}" y="${Hh-10}" fill="#a8a294" font-size="11" text-anchor="middle">away side</text></svg>`;
  $('arrival').innerHTML=`<h3 style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--mut);margin:16px 0 6px">Where the throw arrived</h3>${g}<div class="rr-parts" style="margin-top:4px"><b>${esc(side[0].toUpperCase()+side.slice(1))}, ${esc(height)}</b>. Tag height on the line is the target (green box).</div>`;
}
function renderChips(){
  $('chips').innerHTML=Object.entries(TYPES).filter(([k])=>k==='all'||PLAYS.some(q=>q.type===k)).map(([k,l])=>`<button type="button" data-f="${k}" class="${k===filter?'on':''}">${l}</button>`).join('');
}
function renderList(){
  $('list').innerHTML=list.map((p,i)=>{const b=build(p);const o=p.result?p.result==='out':b.rTotal>b.dTotal, g=p.ours?!o:o; const tag=b.rTotal==null?['td','Pop '+b.dTotal.toFixed(2)]:[g?'out':'safe',(o?'Out':'Safe')+' · '+Math.abs(b.rTotal-b.dTotal).toFixed(2)];
    return `<button type="button" data-i="${i}" class="${i===idx?'on':''}"><span><b>${esc(p.title)}</b><br><small>${esc(metaOf(p))}</small></span><span class="rr-tag ${tag[0]}">${tag[1]}</span></button>`;}).join('');
}
$('speeds').innerHTML=[.25,.5,1].map(s=>`<button type="button" data-s="${s}" class="${s===speed?'on':''}">${s}x</button>`).join(' ');
root.addEventListener('click',e=>{const b=e.target.closest('button');if(!b||!root.contains(b))return;
  if(b.dataset.f){filter=b.dataset.f;list=filter==='all'?PLAYS:PLAYS.filter(p=>p.type===filter);renderChips();pick(0);}
  else if(b.dataset.i!=null){pick(+b.dataset.i);}
  else if(b.dataset.s){const tn=cur();speed=+b.dataset.s;t0=performance.now()-tn*1000/speed;tPause=tn;root.querySelectorAll('[data-s]').forEach(x=>x.classList.toggle('on',x===b));}
  else if(b.dataset.id==='play'){if(playing){tPause=cur();playing=false;b.textContent='Play';b.classList.remove('on');}else{t0=performance.now()-tPause*1000/speed;playing=true;b.textContent='Pause';b.classList.add('on');}}
  else if(b.dataset.id==='prev') pick(idx-1); else if(b.dataset.id==='next') pick(idx+1);
});
root.addEventListener('keydown',e=>{if(e.key==='ArrowRight')pick(idx+1);if(e.key==='ArrowLeft')pick(idx-1);});
PLAYS.forEach(q=>{q.ours=!!q.our_runner&&!(q.our_catcher||q.our_pitcher);}); renderChips(); pick(0);
root.__setT=t=>{playing=false;tPause=t;};
(function frame(){if(!root.isConnected)return;const t=cur();draw(B,list[idx],t);clocks(B,t);$('tnow').textContent=t.toFixed(2)+' s';requestAnimationFrame(frame);})();
}

}
window.gboRunReplay={mount};
})();
"""
