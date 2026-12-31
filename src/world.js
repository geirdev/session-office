/* ---------- 사무실 세계 ---------- */
const T=16,RW=12,RH=10,HALL=3,LOB=8,LEFT=2,WING=2;
const FLOORS=[['#c98d5c','#bd8050','#d69c6b'],['#5f93a8','#578a9f','#6b9fb3'],['#a87393','#9d6888','#b5809f'],['#7d9a5f','#739056','#8aa66c'],['#c2766a','#b66b5f','#cd8478'],['#7b7bb5','#7171ab','#8888c0']];
const WALLS=[['#f2e3c4','#d9c49c'],['#dfeef0','#b9d0d6'],['#f4dce6','#d9b6c6'],['#e8efd2','#c6d2a4'],['#f8dfd2','#dfbba8'],['#e2e0f4','#bfbce0']];
const WINGS=['#3f6fc4','#c4553f','#4a9466','#8a5ab8','#c08a2c','#2f8f96'];
const SOFA=['#4f8f8a','#d08a3c','#5b78b8','#a8567a','#6d8f4e','#8060b0'];
const mix=n=>{n=Math.imul(n^n>>>15,2246822507);n=Math.imul(n^n>>>13,3266489909);return(n^n>>>16)>>>0};
const hash=s=>mix([...String(s)].reduce((a,c)=>Math.imul(a^c.charCodeAt(0),16777619)>>>0,2166136261));

class World{
 constructor(cols){this.cols=cols;this.rooms=[];this.people=new Map();this.links=[];this.wings=[];this.tall=LOB+RH+HALL;this.t=0;this.key='';this.first=true}
 get W(){return(LEFT+this.cols*RW)*T}
 get H(){return this.tall*T}
 /* 자리 배치. 부서 수나 직원 자리 수가 바뀔 때만 다시 만든다 */
 build(ss){
  const key=this.cols+'|'+ss.map(s=>s.project+'/'+s.id+':'+Math.min(5,s.staff.length)+(s.state==='empty')).join();if(key===this.key)return;this.key=key;
  /* 프로젝트마다 구역을 하나씩 준다. 작은 구역은 한 줄에 나란히 놓는다 */
  const groups=new Map();ss.forEach(s=>groups.has(s.project)?groups.get(s.project).push(s):groups.set(s.project,[s]));
  this.rooms=[];this.wings=[];this.free=[];let col=0,y=LOB,tall=0;const pad=()=>{for(;col<this.cols&&col;col++)this.free.push([LEFT+col*RW,y+WING])};
  for(const[name,l]of groups){const w=Math.min(l.length,this.cols),rows=Math.ceil(l.length/w);if(col+w>this.cols){pad();y+=tall;col=tall=0}
   this.wings.push({name,x:LEFT+col*RW,y,w:w*RW,h:hash(name)});
   l.forEach((s,i)=>this.rooms.push({id:s.id,x:LEFT+(col+i%w)*RW,y:y+WING+Math.floor(i/w)*(RH+HALL),h:hash(s.project+'/'+s.id),n:Math.min(5,s.staff.length),empty:s.state==='empty'}));
   for(let i=l.length;i<rows*w;i++)this.free.push([LEFT+(col+i%w)*RW,y+WING+Math.floor(i/w)*(RH+HALL)]);
   col+=w;tall=Math.max(tall,WING+rows*(RH+HALL))}
  pad();this.tall=y+(tall||RH+HALL);
  this.rooms.forEach((r,i)=>{let v=r.h%6;const near=this.rooms.slice(Math.max(0,i-4),i).map(q=>q.v);while(near.includes(v))v=(v+1)%6;r.v=v});
  const w=this.W/T,h=this.H/T;this.gw=w;this.gh=h;this.block=new Uint8Array(w*h);this.obj=[];this.bg=mk(this.W,this.H);const c=this.bg.getContext('2d');
  const wall=(x,y,ww,hh)=>{for(let j=y;j<y+hh;j++)for(let i=x;i<x+ww;i++)if(i>=0&&i<w&&j<h)this.block[j*w+i]=1};
  this.wall=wall;
  /* 복도 */
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){const e=(x+y)%2;c.fillStyle=e?'#d9d2c6':'#e2dcd1';c.fillRect(x*T,y*T,T,T);c.fillStyle='#cbc3b5';c.fillRect(x*T,y*T+15,T,1);c.fillRect(x*T+15,y*T,1,T);c.fillStyle='#ece7de';c.fillRect(x*T,y*T,T,1)}
  this.lobby(c);this.wings.forEach(g=>this.wing(c,g));this.free.forEach(f=>this.garden(c,...f));this.rooms.forEach(r=>this.room(c,r));
  /* 사람은 자리를 잃지 않게 새 배치로 옮긴다 */
  this.moved=true;
 }
 put(img,x,y,base,extra){this.obj.push({img,x:Math.round(x),y:Math.round(y),b:base??y+img.height,...extra})}
 shade(c,x,y,w,h=3){c.fillStyle='rgba(43,29,51,.2)';c.fillRect(x+2,y-h,w-2,h+1);c.fillRect(x+4,y+1,w-6,1)}
 wallFace(c,x,y,w,[a,b],up=0){c.fillStyle=a;c.fillRect(x,y,w,32+up);y+=up;c.fillStyle=b;c.fillRect(x,y+23,w,9);c.fillStyle=tone(b,-.2);c.fillRect(x,y+22,w,1);c.fillRect(x,y+30,w,2);c.fillStyle=tone(b,.2);c.fillRect(x,y+24,w,1);
  for(let i=x+10;i<x+w;i+=22){c.fillStyle=tone(b,-.12);c.fillRect(i,y+25,1,5)}c.fillStyle='rgba(43,29,51,.2)';c.fillRect(x,y+32,w,4);c.fillStyle='rgba(43,29,51,.1)';c.fillRect(x,y+36,w,3)}
 /* 대부서 간판이 걸리는 처마 */
 wing(c,g){
  const x=g.x*T,y=g.y*T,w=g.w*T,k=g.color=WINGS[g.h%6];this.wall(g.x,g.y,g.w,WING);
  c.fillStyle=INK;c.fillRect(x,y+4,w,28);c.fillStyle=k;c.fillRect(x+2,y+6,w-4,24);c.fillStyle=tone(k,.25);c.fillRect(x+2,y+6,w-4,2);c.fillStyle=tone(k,-.25);c.fillRect(x+2,y+25,w-4,5);
  for(let i=x+2;i<x+w-2;i+=16){c.fillStyle=tone(k,-.25);c.fillRect(i,y+8,1,17);c.fillStyle=(i>>4)%2?'#fff3d6':tone(k,.35);c.fillRect(i,y+25,Math.min(16,x+w-2-i),5);c.fillStyle=INK;c.fillRect(i,y+30,1,2)}
 }
 garden(c,gx,gy){
  const x=gx*T,y=gy*T;for(let j=0;j<RH;j++)for(let i=0;i<RW;i++){c.fillStyle=(i+j)%2?'#7fb069':'#77a862';c.fillRect(x+i*T,y+j*T,T,T);c.fillStyle='#93c47d';c.fillRect(x+i*T+(i*5+j*3)%12,y+j*T+(i*7+j*5)%12,2,1);if((i*3+j*5)%7===0){c.fillStyle=(i+j)%3?'#ffd66b':'#ff9db0';c.fillRect(x+i*T+7,y+j*T+8,2,2)}}
  c.fillStyle=INK;c.fillRect(x,y,RW*T,1);c.fillRect(x,y+RH*T-1,RW*T,1);c.fillRect(x,y,1,RH*T);c.fillRect(x+RW*T-1,y,1,RH*T);
  this.shade(c,x+70,y+92,46);this.put(furn('sofa','#a9643f'),x+70,y+68);[[20,30,0],[150,34,1],[30,104,2],[146,100,0],[84,24,1]].forEach(([a,b,v])=>{this.shade(c,x+a,y+b+29,18);this.put(furn('plant',v),x+a,y+b)});this.wall(gx,gy,RW,RH)
 }
 lobby(c){
  const W=this.W,w=this.gw,narrow=w<20,cx=Math.floor(narrow?w*.44:w/2);this.wall(0,0,w,2);
  /* 로비 카펫과 벽, 창밖 */
  for(let x=0;x<W;x+=T)for(let y=32;y<LOB*T-20;y+=T){c.fillStyle=(x/T+y/T)%2?'#4d8f86':'#478880';c.fillRect(x,y,T,T);c.fillStyle='#56998f';c.fillRect(x+3,y+4,2,1);c.fillRect(x+11,y+11,2,1)}
  c.fillStyle='#e8c04a';c.fillRect(0,LOB*T-23,W,2);c.fillStyle='#2f665f';c.fillRect(0,LOB*T-21,W,2);
  this.wallFace(c,0,0,W,['#f6ead0','#a9643f']);
  const hr=new Date().getHours(),night=hr<6||hr>=19,dusk=hr>=17&&hr<19,sky=night?['#2a2f66','#474c8f']:dusk?['#f29a6b','#ffd08a']:['#7cc8f0','#bfe8fa'];
  for(let x=(narrow?52:64);x+58<W-(narrow?36:104);x+=70){c.fillStyle=INK;c.fillRect(x-2,3,60,19);c.fillStyle='#fff';c.fillRect(x-1,4,58,17);c.fillStyle=sky[0];c.fillRect(x+1,5,54,14);c.fillStyle=sky[1];c.fillRect(x+1,12,54,7);
   for(let i=0;i<8;i++){const bh=3+(mix(x+i*7)%8);c.fillStyle=night?'#1d2048':dusk?'#a8596b':'#6f9fc4';c.fillRect(x+2+i*7,19-bh,5,bh);if(night){c.fillStyle='#ffe08a';c.fillRect(x+3+i*7,20-bh,1,1);c.fillRect(x+5+i*7,22-bh>18?18:22-bh,1,1)}}
   c.fillStyle='#fff';c.fillRect(x+27,4,2,17);
   if(!night){c.fillStyle='rgba(255,246,200,.16)';for(let k=0;k<44;k++)c.fillRect(x-k*.5|0,34+k,50,1)}}
  /* 엘리베이터: 새 직원이 들어오고 나가는 곳 */
  c.drawImage(furn('lift'),narrow?6:14,-1);this.gate=[narrow?1:1,2];
  /* 내 책상 */
  const bx=cx*T-33,by=3*T+6;c.fillStyle='#7d3f52';c.fillRect(bx-14,by-14,94,66);c.fillStyle='#e8c04a';c.fillRect(bx-12,by-12,90,1);c.fillRect(bx-12,by+49,90,1);c.fillRect(bx-12,by-12,1,62);c.fillRect(bx+77,by-12,1,62);
  this.shade(c,bx,by+29,66);this.put(furn('boss'),bx,by);this.wall(cx-2,3,4,2);this.me=[bx+23,by-13];this.desk=[bx+33,by];
  this.queue=[];for(let i=0;i<8;i++)this.queue.push([cx+[0,-1,1,-2,2,-3,3,-4][i]*(narrow?1.3:1.6)-.5,6.3]);
  /* 휴게실 */
  if(narrow){this.put(furn('vend'),W-30,6);this.wall(w-2,2,2,1);this.put(furn('plant',0),W-20,54);this.cafe=[[w-3,3.2],[w-2.4,4.6],[w-3.6,5.2],[1,4],[2.2,5],[.6,5.4]]}
  else{this.put(furn('bar'),W-100,16);this.put(furn('vend'),W-32,4);this.wall(w-7,2,7,1);this.shade(c,W-86,95,46);this.put(furn('sofa','#d08a3c'),W-86,71);this.wall(w-6,5,3,1);this.put(furn('plant',1),W-26,62);this.wall(w-2,5,1,1);
   this.cafe=[[w-6.4,3.1],[w-5,3.3],[w-3.4,3.1],[w-7.6,4.6],[w-8.8,3.4],[w-2.4,3.6],[w-9,5.4],[w-7.4,6]];
   this.shade(c,86,95,46);this.put(furn('sofa','#5b78b8'),86,71);this.wall(5,5,4,1);this.put(furn('plant',2),66,64);this.put(furn('plant',0),138,64);this.wall(4,5,1,1);this.wall(8,5,1,1)}
 }
 room(c,r){
  const x=r.x*T,y=r.y*T,w=RW*T,h=RH*T,v=r.v,[a,b,l]=FLOORS[v],wood=v===0||v===4;
  c.fillStyle='rgba(43,29,51,.22)';c.fillRect(x,y+h,w,4);
  for(let j=0;j<RH;j++)for(let i=0;i<RW;i++){const X=x+i*T,Y=y+j*T;
   if(wood){c.fillStyle=a;c.fillRect(X,Y,T,T);for(let k=0;k<4;k++){c.fillStyle=(i*3+k+j)%3?a:b;c.fillRect(X,Y+k*4,T,3);c.fillStyle=tone(b,-.08);c.fillRect(X,Y+k*4+3,T,1);if((i+k+j*2)%3===0)c.fillRect(X+((i*5+k*7+j*3)%16),Y+k*4,1,3);c.fillStyle=l;c.fillRect(X+((i*7+k*3)%12),Y+k*4,3,1)}}
   else{c.fillStyle=(i+j)%2?a:b;c.fillRect(X,Y,T,T);c.fillStyle=l;c.fillRect(X+3,Y+3,1,1);c.fillRect(X+10,Y+7,1,1);c.fillRect(X+6,Y+12,1,1)}}
  this.wallFace(c,x,y,w,WALLS[v],16);
  /* 러그 */
  const rc=SOFA[(v+2)%6];c.fillStyle=tone(rc,-.2);c.fillRect(x+18,y+16+82,72,48);c.fillStyle=rc;c.fillRect(x+20,y+16+84,68,44);c.fillStyle=tone(rc,.35);c.fillRect(x+23,y+16+87,62,1);c.fillRect(x+23,y+16+124,62,1);c.fillRect(x+23,y+16+87,1,38);c.fillRect(x+84,y+16+87,1,38);
  /* 벽과 문틀 */
  c.fillStyle=INK;c.fillRect(x,y,w,1);c.fillRect(x,y,2,h);c.fillRect(x+w-2,y,2,h);c.fillStyle='#6b5470';c.fillRect(x+2,y,3,h);c.fillRect(x+w-5,y,3,h);c.fillStyle=INK;c.fillRect(x+5,y,1,h);c.fillRect(x+w-6,y,1,h);
  const dx=x+88;for(const[p,q]of[[x,dx-x],[dx+32,x+w-dx-32]]){c.fillStyle=INK;c.fillRect(p,y+h-10,q,10);c.fillStyle='#8a6d90';c.fillRect(p+1,y+h-9,q-2,4);c.fillStyle='#6b5470';c.fillRect(p+1,y+h-5,q-2,4)}
  c.fillStyle='#8f5a34';c.fillRect(dx-2,y+h-11,3,11);c.fillRect(dx+31,y+h-11,3,11);c.fillStyle='rgba(43,29,51,.18)';c.fillRect(dx+1,y+h-3,30,3);
  c.fillStyle='#5a4660';c.fillRect(dx+4,y+h+2,24,8);c.fillStyle='#7a6280';c.fillRect(dx+5,y+h+3,22,6);
  this.wall(r.x,r.y,RW,3);this.wall(r.x,r.y,1,RH);this.wall(r.x+RW-1,r.y,1,RH);this.wall(r.x,r.y+RH-1,RW,1);
  for(const i of[5,6]){this.block[(r.y+RH-1)*this.gw+r.x+i]=0}
  r.door=[r.x+5.5,r.y+RH-1];r.seats=[];
  if(r.empty){this.shade(c,x+20,y+92,34);this.put(furn('boxes'),x+20,y+64);this.shade(c,x+120,y+136,34);this.put(furn('boxes'),x+120,y+108);this.shade(c,x+70,y+128,34);this.put(furn('boxes'),x+70,y+100);this.put(furn('rack'),x+160,y+36);return}
  /* 직원 책상은 벽을 보고, 팀장 책상은 앞을 본다 */
  const n=r.n;let px=x+9;for(let i=0;i<n;i++){this.shade(c,px,y+77,34);this.put(furn('desk'),px,y+47,y+76,{screen:[r,i]});r.seats.push([(px+7)/T,r.y+4.35]);this.put(furn('chair',TOP[(r.h+i*3)%8]),px+9,y+78,y+97);this.wall(Math.floor((px+6)/T),r.y+3,2,2);px+=35}
  const fill=[['shelf',r.h%2],['rack'],['plant',r.h%3],['shelf',1],['cooler'],['plant',(r.h>>4)%3],['shelf',0]];let k=r.h%3;
  while(px<x+w-22&&k<30){const[f,q]=fill[k++%7],im=furn(f,q||0);if(px+im.width>x+w-7)continue;const top=y+74-im.height;this.shade(c,px,y+74,im.width);this.put(im,px,top,y+74,f==='rack'?{rack:1}:{});this.wall(Math.floor(px/T),r.y+3,Math.ceil(im.width/T),1);px+=im.width+5+(r.h>>k)%6}
  this.shade(c,x+29,y+137,50);this.put(furn('lead'),x+29,y+112,y+137,{lap:r});this.wall(r.x+2,r.y+7,3,1);r.lead=[r.x+2.8,r.y+6.05];
  const s=SOFA[v];this.shade(c,x+132,y+136,46);this.put(furn('sofa',s),x+132,y+112,y+135);this.wall(r.x+8,r.y+7,3,1);this.put(furn('plant',(r.h>>6)%3),x+w-26,y+80,y+109);this.wall(r.x+RW-2,r.y+6,1,1);r.sofa=[r.x+8.6,r.y+6.5];
 }
 /* 길 찾기: 칸 단위로 돌아간다 */
 path(a,b){
  const w=this.gw,h=this.gh,fx=v=>Math.max(0,Math.min(w-1,Math.round(v))),fy=v=>Math.max(0,Math.min(h-1,Math.round(v))),s=fy(a[1])*w+fx(a[0]),e=fy(b[1])*w+fx(b[0]);
  if(s===e)return[b];const from=new Int32Array(w*h).fill(-1),q=[e];from[e]=e;
  for(let i=0;i<q.length;i++){const n=q[i];if(n===s)break;const x=n%w;for(const m of[n-1,n+1,n-w,n+w]){if(m<0||m>=w*h||from[m]>=0||(m===n-1&&!x)||(m===n+1&&x===w-1))continue;if(this.block[m]&&m!==s&&this.block[n]===0)continue;if(this.block[m]&&m!==s&&n!==e)continue;from[m]=n;q.push(m)}}
  if(from[s]<0)return[b];const out=[];let n=s;while(n!==e){n=from[n];out.push([n%w,n/w|0])}out[out.length-1]=b;return out;
 }
 sync(ss,links){
  this.build(ss);this.links=links;this.by=new Map(ss.map(s=>[s.id,s]));const want=new Map();let wait=0,rest=0;
  this.rooms.forEach(r=>{const s=this.by.get(r.id);r.s=s;if(r.empty)return;
   if(s.state==='waiting')want.set(s.id,{to:this.queue[wait++%8],act:'hand',dir:'u',tag:'!'});
   else if(s.state==='done'){const c=this.cafe[rest++];want.set(s.id,c?{to:c,act:'mug',dir:'d',tag:'v'}:{to:r.sofa,act:'mug0',dir:'d',tag:'v'})}
   else if(s.state==='working')want.set(s.id,{to:r.lead,act:'type',dir:'d',tag:'.'});
   if(want.has(s.id))Object.assign(want.get(s.id),{lead:1,room:r});
   s.staff.slice(0,5).forEach((a,i)=>{const id=s.id+'/'+a.id;if(a.state==='working')want.set(id,{to:r.seats[i],act:'type',dir:'u',room:r,seat:i});else want.set(id,{to:[r.x+6.4+i%3*1.4,r.y+5.4+(i%2)*.8],act:'mug',dir:'d',room:r,tag:'v'})});
  });
  for(const[id,w]of want){let p=this.people.get(id);
   if(!p){p={id,L:look(hash(id)),x:w.to[0],y:w.to[1],way:[]};if(!this.first){p.x=this.gate[0]+.4;p.y=this.gate[1]}this.people.set(id,p)}
   const k=w.to.join();if(p.goal!==k||p.gone||this.moved){if(this.first||this.moved&&!p.way.length&&p.goal!==undefined&&p.act===w.act){p.x=w.to[0];p.y=w.to[1];p.way=[]}else p.way=this.path([p.x,p.y],w.to)}
   Object.assign(p,{goal:k,act:w.act,face:w.dir,tag:w.tag,lead:w.lead,room:w.room,seat:w.seat,gone:false});
  }
  for(const p of this.people.values())if(!want.has(p.id)&&!p.gone){p.gone=true;p.goal='';p.tag='';p.way=this.first?[]:this.path([p.x,p.y],[this.gate[0]+.4,this.gate[1]])}
  this.first=this.moved=false;
 }
 step(dt){this.t+=dt;
  for(const p of this.people.values()){let d=dt*(p.gone?4.2:3.6);while(d>0&&p.way.length){const[x,y]=p.way[0],vx=x-p.x,vy=y-p.y,l=Math.hypot(vx,vy);if(l<.02){p.way.shift();continue}p.dir=Math.abs(vx)>Math.abs(vy)?(vx>0?'r':'l'):vy>0?'d':'u';const m=Math.min(d,l);p.x+=vx/l*m;p.y+=vy/l*m;d-=m;if(m===l)p.way.shift()}
   if(p.gone&&!p.way.length)this.people.delete(p.id)}
 }
 busy(){for(const p of this.people.values())if(p.way.length)return true;return false}
 screen(c,x,y,on,seed){ /* 모니터 화면 16x9 */
  c.fillStyle=on?'#1f3a6b':'#1a1f30';c.fillRect(x,y,16,9);if(!on)return;const C=['#7fe0b0','#ffd66b','#8fd3f0','#ff9db0','#fff'],o=Math.floor(this.t*3+seed%7);
  for(let i=0;i<4;i++){const n=mix(seed+(i+o)*13);c.fillStyle=C[n%5];c.fillRect(x+1+(n>>>3)%4,y+1+i*2,3+(n>>>6)%8,1)}}
 cable(c){
  const at=id=>this.rooms.find(r=>r.id===id);
  this.links.slice(0,9).forEach((k,i)=>{let a=at(k.a.id),b=at(k.b.id);if(!a||!b)return;if(a.y>b.y||a.y===b.y&&a.x>b.x)[a,b]=[b,a];
   const lane=6+(i%5)*7,off=(i%3)*7-7,ax=(a.x+6)*T+off,bx=(b.x+6)*T-off,ay=(a.y+RH)*T,by=(b.y+RH)*T,P=[[ax,ay+2],[ax,ay+lane+4]];
   if(a.y===b.y)P.push([bx,ay+lane+4]);else{const g=5+(i%4)*6;P.push([g,ay+lane+4],[g,by+lane+4],[bx,by+lane+4])}P.push([bx,by+2]);
   k.mid=a.y===b.y?[(ax+bx)/2,ay+lane+4]:[(P[4][0]+P[3][0])/2,by+lane+4];
   const col=k.scene?'#ff5a4a':'#3f7fd6',seg=(w,s,o=0)=>{c.fillStyle=s;for(let j=1;j<P.length;j++){const[x,y]=P[j-1],[u,v]=P[j];c.fillRect(Math.min(x,u)-(w>>1),Math.min(y,v)-(w>>1)+o,Math.abs(u-x)+w,Math.abs(v-y)+w)}};
   seg(5,'rgba(43,29,51,.25)',1);seg(4,INK);seg(2,col);
   let len=0;const L=P.slice(1).map((p,j)=>{const l=Math.abs(p[0]-P[j][0])+Math.abs(p[1]-P[j][1]);len+=l;return l});
   for(let n=0;n<len/60;n++){let d=(this.t*34+n*60)%len,j=0;while(d>L[j]){d-=L[j];j++}const[x,y]=P[j],[u,v]=P[j+1],f=L[j]?d/L[j]:0;c.fillStyle='#fff';c.fillRect(Math.round(x+(u-x)*f)-1,Math.round(y+(v-y)*f)-1,3,3)}
   for(const[x,y]of[P[0],P[P.length-1]]){c.fillStyle=INK;c.fillRect(x-4,y-2,8,6);c.fillStyle=col;c.fillRect(x-3,y-1,6,4);c.fillStyle='#fff';c.fillRect(x-2,y,1,2);c.fillRect(x+1,y,1,2)}
  });
 }
 draw(c){
  c.imageSmoothingEnabled=false;c.drawImage(this.bg,0,0);this.cable(c);
  const list=this.obj.map(o=>({b:o.b,o})),t=this.t;
  const boss=once('me',()=>({s:SKIN[0],h:'#3a2630',c:'#e8c04a',p:PANTS[0],st:4}));list.push({b:this.desk[1]+8,me:1});
  for(const p of this.people.values())list.push({b:p.y*T+27+(p.act==='type'&&!p.way.length&&p.lead?-6:0),p});
  list.sort((a,b)=>a.b-b.b);
  for(const{o,p,me}of list){
   if(me){c.drawImage(man(boss,'d',Math.floor(t*2)%5?'type0':'type1',0),...this.me);continue}
   if(o){c.drawImage(o.img,o.x,o.y);
    if(o.screen){const[r,i]=o.screen,a=r.s?.staff[i];this.screen(c,o.x+9,o.y+2,a?.state==='working',hash(a?.id||i))}
    if(o.lap){const on=o.lap.s?.state==='working';c.fillStyle=on?'#8ff0ff':'#8790ab';c.fillRect(o.x+24,o.y+5,2,2)}
    if(o.rack)for(let i=0;i<6;i++){c.fillStyle=(Math.floor(t*4)+i*3)%5?'#7fe0b0':'#2f6f5a';c.fillRect(o.x+5,o.y+6+i*5,1,1);c.fillStyle=(Math.floor(t*3)+i)%4?'#ffd66b':'#7a5a20';c.fillRect(o.x+7,o.y+6+i*5,1,1)}
    continue}
   const go=p.way.length,x=Math.round(p.x*T)-2,y=Math.round(p.y*T)-10,k=Math.floor(t*8+hash(p.id)%4)%4;
   if(p.act!=='type'||go){c.fillStyle='rgba(43,29,51,.25)';c.fillRect(x+4,y+26,12,2)}
   const pose=go?'walk'+k:p.act==='type'?'type'+(Math.floor(t*6+hash(p.id)%3)%2):p.act==='hand'?(Math.floor(t*2.5)%2?'hand':'stand'):p.act,dir=go?p.dir:p.face;
   const im=man(p.L,dir==='l'?'r':dir,pose,p.lead?1:0);
   if(dir==='l'){c.save();c.translate(x+20,y);c.scale(-1,1);c.drawImage(im,0,0);c.restore()}else c.drawImage(im,x,y);
  }
  /* 불 꺼진 방 */
  for(const r of this.rooms)if(r.s&&(r.s.state==='off'||r.empty)){c.fillStyle=r.empty?'rgba(30,22,52,.42)':'rgba(30,22,52,.62)';c.fillRect(r.x*T+2,r.y*T+1,RW*T-4,RH*T-2)}
  /* 유니티 에디터를 쥐고 있는 부서 */
  for(const r of this.rooms)if(r.s?.pad){c.drawImage(bubble('u'),r.x*T+66,r.y*T+86+Math.round(Math.sin(t*2.5)*1.5))}
  /* 말풍선은 맨 위에 */
  for(const p of[...this.people.values()].sort((a,b)=>a.y-b.y)){if(!p.tag||(p.way.length&&p.tag!=='!'))continue;if(p.tag==='.'&&hash(p.id+Math.floor(t/4))%3)continue;const up=p.tag==='!'?Math.round(Math.abs(Math.sin(t*4))*3):0;c.drawImage(bubble(p.tag==='.'?'.'+Math.floor(t*3)%4:p.tag),Math.round(p.x*T)+(p.act==='type'?8:0),Math.round(p.y*T)-26-up)}
 }
}
