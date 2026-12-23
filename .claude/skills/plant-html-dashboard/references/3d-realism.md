# 3D realism recipe (custom WebGL2 renderer, no Three.js needed)

All changes are in the fragment shader + one extra backdrop pass. Data, labels and layout are untouched.

## 1. Backdrop pass (before meshes)
Full-screen triangle, no vertex buffer:
```glsl
// VS
#version 300 es
out vec2 v;void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);v=p;gl_Position=vec4(p*2.-1.,1.,1.);}
// FS
#version 300 es
precision highp float;in vec2 v;uniform vec3 uTop;uniform vec3 uBot;out vec4 o;
void main(){float t=smoothstep(.3,1.05,v.y);vec3 c=mix(uBot,uTop,t);float d=distance(v,vec2(.5,.55));c*=1.-.07*smoothstep(.35,.95,d);o=vec4(c,1.);}
```
JS: after `gl.clear`, `useProgram(bg)`, set uBot = clear colour, uTop = day `[.76,.83,.90]` / night `[.035,.06,.1]` / holo `[.01,.025,.07]`,
`disable(DEPTH_TEST); depthMask(false); bindVertexArray(null); drawArrays(TRIANGLES,0,3);` then re-enable. Wrap in try/catch and fall back to plain clear.

## 2. Environment reflection
```glsl
vec3 env(vec3 r){float y=r.y;
 vec3 top=uNight==1?vec3(.05,.08,.14):vec3(.42,.56,.78);
 vec3 hor=uNight==1?vec3(.22,.28,.38):vec3(1.,.98,.94);
 vec3 gnd=uNight==1?vec3(.03,.035,.05):vec3(.30,.31,.31);
 vec3 c=y>0.?mix(hor,top,pow(clamp(y,0.,1.),.5)):mix(hor,gnd,pow(clamp(-y,0.,1.),.3));
 c+=vec3(1.)*smoothstep(.07,0.,abs(y-.16))*(uNight==1?.18:.6);              // softbox band
 c+=vec3(1.)*smoothstep(.05,0.,abs(y-.62))*smoothstep(.2,.9,r.x)*(uNight==1?.1:.35);
 return c;}
// in main:
float nv=max(dot(n,e),0.);vec3 R=reflect(-e,n);
vec3 F0=mix(vec3(.04),max(base,vec3(.35)),uMetal);vec3 Fr=F0+(1.-F0)*pow(1.-nv,5.);
vec3 envc=env(R);envc=mix(envc,vec3(dot(envc,vec3(.3333))),uRough*.7);   // rough = blurrier
vec3 refl=envc*Fr*(1.-uRough*.6)*mix(.25,1.,uMetal)*mix(.6,1.,shadow);
```
- Liquid: `col=base*(.42+ndl*.48+hemi*.10)*(.8+.2*n.y)+spec*1.1+env(R)*(.03+.97*pow(1.-nv,5.))*.55;`
- Glass shell: add `env(R)*(.04+.5*fres)*.6`, alpha up to .5 at grazing angles.

## 3. Tone mapping + fog in display space
```glsl
vec3 aces(vec3 x){return clamp((x*(2.51*x+.03))/(x*(2.43*x+.59)+.14),0.,1.);}
col=aces(max(col,vec3(0.))*.8);col=pow(col,vec3(1./2.2));
col=mix(col,uFog,smoothstep(26.,64.,distance(uEye,vPos)));   // uFog = the same RGB as the clear colour
```
Applying fog after gamma with the exact clear colour removes the visible ground edge.

## 4. Contact shading
`if(uKind==0||uKind==3)col*=mix(.7,1.,smoothstep(-.15,1.1,vPos.y));` (floor top ≈ y 0). Legs, pumps and tank bottoms look grounded.

## Check
Playwright with `--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader`; screenshot `#twCanvas` in light, dark and holo, plus a zoomed view; no console errors.
