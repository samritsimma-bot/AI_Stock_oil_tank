# UI patterns (from OIL STOCK AI index.html)

## Liter conversion wrapper for every chart
Tag every tank-level series/band with `tank:i`; chartBox converts % specs to liters:
```js
function liters8(sp){if(sp.unit!=='%'||!sp.series?.length||!sp.series.every(se=>Number.isInteger(se.tank)))return sp;
 const cap=i=>+TWIN.caps[i]||0,cv=(v,i)=>v==null?null:v*cap(i)/100,tanks=[...new Set(sp.series.map(se=>se.tank))],one=tanks.length===1?tanks[0]:null,top=Math.max(1,...tanks.map(cap));
 return {...sp,unit:' L',padL:Math.max(sp.padL??40,54),yMin:0,yMax:top,yFmt:v=>fmt(v),vFmt:v=>fL(v),
  series:sp.series.map(se=>({...se,values:se.values.map(v=>cv(v,se.tank))})),
  bands:(sp.bands||[]).map(b=>Number.isInteger(b.tank)?{...b,hi:b.hi.map(v=>cv(v,b.tank)),lo:b.lo.map(v=>cv(v,b.tank))}:b),
  thresholds:one==null?[]:(sp.thresholds||[]).map(t=>({...t,v:cv(t.v,one)}))}}
```

## Usage in a period (net of refills)
```js
function usage8(i,lo,hi=null){const a=V8.hist[i],cap=+TWIN.caps[i]||0;let net=0,fill=0,n=0,prev=null;
 const add=(x,y)=>{const d=(y-x)*cap/100;if(d>cap*.005)fill+=d;else net+=d;n++};
 for(const r of a){const t=+r.time;if(hi!=null&&t>hi)break;if(t>lo&&prev)add(prev.lv,r.lv);prev=r}
 const v=twinValue(i);if(hi==null&&prev&&v!=null&&+prev.time>=lo)add(prev.lv,v);
 return n?{use:Math.max(0,-net),fill}:null}
// day start in Bangkok: Date.parse(dayKey(new Date())+'T00:00:00+07:00')
```

## Trend fallback forecast
```js
function trend8(i,H){const a=contiguous(V8.hist[i]),v=twinValue(i);if(v==null||!a.length||!H)return [];
 const b=a.slice(-24),n=b.length,cap=+TWIN.caps[i]||1;let k=null;
 if(n>=3){const mx=(n-1)/2,my=mean(b.map(x=>x.lv));let num=0,den=0;b.forEach((x,j)=>{num+=(j-mx)*(x.lv-my);den+=(j-mx)**2});k=den?num/den:null}
 if(k==null||k>0)k=-(+TWIN.use[i]||0)/24*100/cap;   // never forecast a rise
 const t0=+a.at(-1).time;return Array.from({length:H},(_,j)=>({time:new Date(t0+(j+1)*HOUR),lv:clamp(v+k*(j+1),0,100)}))}
```

## Gauge (SVG 200x118)
- Outer band r=91, stroke 5: zones [0,crit] red, [crit,low] gold, [low,high] green, [high,100] red.
- Track r=74, stroke 17, round caps, grey 16 %.
- Fill arc 0→value, status colour with left-to-right gradient (55 % → 100 % opacity), soft drop-shadow.
- Tick labels in liters at crit/low/high (anchor end on left side, start on right), ends "0" and "15,000 L".
- Needle + hub; value below: liters 34 px bold, % 13 px in status colour.

## Status colours
ok → `var(--green)`, low/high → `var(--gold)`, crit → `var(--red)`, unknown → `var(--faint)`.
Card: `border-top:4px solid` status colour, background `linear-gradient(180deg, color-mix(status 9%, panel) 0, panel 58%)`.
Selected card outline neutral (ink 30 %), never red.

## Donut ring
SVG 88x88, r=34, stroke 10, segments via stroke-dasharray, skip segments < 0.3 px.
Palette: train `#3f8fd2`, val/data `#7fd8b0`, test `#f0a35e`, missing `rgba(223,112,128,.55)`; square legend chips.

## Plant theme tokens
bg `#f4f5f7`, panel `#fff`, accent `#c8102e`, red `#e5262e`, top bar 2 px crimson bottom border, active nav `#fdecef`.
