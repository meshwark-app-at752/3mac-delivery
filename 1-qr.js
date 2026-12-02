/* 3mak: minimal QR encoder (byte mode, ECC L, versions 1-6). No dependencies. */
(function(){
var EC={1:[26,7,1],2:[44,10,1],3:[70,15,1],4:[100,20,1],5:[134,26,1],6:[172,18,2]};
var ALIGN={1:[],2:[6,18],3:[6,22],4:[6,26],5:[6,30],6:[6,34]};
var EXP=new Array(512),LOG=new Array(256);
(function(){var x=1;for(var i=0;i<255;i++){EXP[i]=x;LOG[x]=i;x<<=1;if(x&0x100)x^=0x11d}for(var i=255;i<512;i++)EXP[i]=EXP[i-255]})();
function mul(a,b){return (a===0||b===0)?0:EXP[LOG[a]+LOG[b]]}
function rsGen(n){var g=[1];for(var i=0;i<n;i++){var ng=[];for(var j=0;j<g.length+1;j++)ng.push(0);
 for(var j=0;j<g.length;j++){ng[j]^=g[j];ng[j+1]^=mul(g[j],EXP[i])}g=ng}return g}
function rsEnc(data,n){
 var gen=rsGen(n),res=[];for(var i=0;i<n;i++)res.push(0);
 for(var i=0;i<data.length;i++){var f=data[i]^res[0];res.shift();res.push(0);for(var j=0;j<n;j++)res[j]^=mul(gen[j+1],f)}
 return res;
}
function utf8(s){var out=[];for(var i=0;i<s.length;i++){var c=s.charCodeAt(i);
 if(c<128)out.push(c);
 else if(c<2048){out.push(192|(c>>6),128|(c&63))}
 else if(c>=0xd800&&c<0xdc00){var c2=s.charCodeAt(++i);var cp=0x10000+((c-0xd800)<<10)+(c2-0xdc00);out.push(240|(cp>>18),128|((cp>>12)&63),128|((cp>>6)&63),128|(cp&63))}
 else out.push(224|(c>>12),128|((c>>6)&63),128|(c&63))}
 return out}
function funcMap(n,ver){
 var f=[];for(var i=0;i<n;i++){f.push(new Array(n).fill(false))}
 function mark(r,c){if(r>=0&&r<n&&c>=0&&c<n)f[r][c]=true}
 for(var r=-1;r<=7;r++)for(var c=-1;c<=7;c++){mark(r,c);mark(r,n-8+c);mark(n-8+r,c)}
 for(var i=0;i<n;i++){mark(6,i);mark(i,6)}
 var al=ALIGN[ver];
 for(var i=0;i<al.length;i++)for(var j=0;j<al.length;j++){
  var r=al[i],c=al[j];
  if((r===6&&c===6)||(r===6&&c===n-7)||(r===n-7&&c===6))continue;
  for(var dr=-2;dr<=2;dr++)for(var dc=-2;dc<=2;dc++)mark(r+dr,c+dc);
 }
 mark(n-8,8);
 for(var i=0;i<9;i++){mark(8,i);mark(i,8)}
 for(var i=0;i<8;i++){mark(8,n-1-i);mark(n-1-i,8)}
 return f;
}
function drawFunc(n,ver){
 var m=[];for(var i=0;i<n;i++)m.push(new Array(n).fill(0));
 function setF(r,c,v){if(r>=0&&r<n&&c>=0&&c<n)m[r][c]=v}
 function finder(r0,c0){
  for(var r=-1;r<=7;r++)for(var c=-1;c<=7;c++){
   var rr=r0+r,cc=c0+c;if(rr<0||rr>=n||cc<0||cc>=n)continue;
   var inb=(r>=0&&r<=6&&(c===0||c===6))||(c>=0&&c<=6&&(r===0||r===6))||(r>=2&&r<=4&&c>=2&&c<=4);
   setF(rr,cc,inb?1:0);
  }
 }
 finder(0,0);finder(0,n-7);finder(n-7,0);
 var al=ALIGN[ver];
 for(var i=0;i<al.length;i++)for(var j=0;j<al.length;j++){
  var r=al[i],c=al[j];
  if((r===6&&c===6)||(r===6&&c===n-7)||(r===n-7&&c===6))continue;
  for(var dr=-2;dr<=2;dr++)for(var dc=-2;dc<=2;dc++){
   var on=(Math.abs(dr)===2||Math.abs(dc)===2||(dr===0&&dc===0))?1:0;
   setF(r+dr,c+dc,on);
  }
 }
 for(var i=8;i<n-8;i++){setF(6,i,(i%2===0)?1:0);setF(i,6,(i%2===0)?1:0)}
 setF(n-8,8,1);
 return m;
}
function fmtBits(mask){
 var data=(1<<3)|mask;
 var d=data<<10;
 for(var i=4;i>=0;i--){if((d>>>(10+i))&1)d^=(0x537<<i)}
 return (((data<<10)|d)^0x5412)&0x7fff;
}
function putFormat(m,mask){
 var n=m.length,f=fmtBits(mask);
 for(var i=0;i<15;i++){
  var b=(f>>i)&1;
  if(i<6)m[i][8]=b;else if(i<8)m[i+1][8]=b;else m[n-15+i][8]=b;
  if(i<8)m[8][n-1-i]=b;else if(i<9)m[8][15-i-1+1]=b;else m[8][15-i-1]=b;
 }
 m[n-8][8]=1;
}
function build(text){
 var bytes=utf8(text),ver=0;
 for(var v=1;v<=6;v++){var cap=EC[v][0]-EC[v][1]*EC[v][2];if(cap-2>=bytes.length){ver=v;break}}
 if(!ver)return null;
 var tot=EC[ver][0],ecn=EC[ver][1],nblk=EC[ver][2],dataCap=tot-ecn*nblk;
 var bits=[];
 function put(val,len){for(var i=len-1;i>=0;i--)bits.push((val>>i)&1)}
 put(4,4);put(bytes.length,8);
 for(var i=0;i<bytes.length;i++)put(bytes[i],8);
 var cap=dataCap*8;
 if(bits.length>cap)return null;
 var term=Math.min(4,cap-bits.length);for(var i=0;i<term;i++)bits.push(0);
 while(bits.length%8)bits.push(0);
 var pads=[0xEC,0x11],pi=0;
 while(bits.length<cap)put(pads[pi++%2],8);
 var dw=[];for(var i=0;i<bits.length;i+=8){var b=0;for(var j=0;j<8;j++)b=(b<<1)|bits[i+j];dw.push(b)}
 var per=dataCap/nblk,blocks=[],ecb=[];
 for(var b=0;b<nblk;b++){var d=dw.slice(b*per,(b+1)*per);blocks.push(d);ecb.push(rsEnc(d,ecn))}
 var out=[];
 for(var i=0;i<per;i++)for(var b=0;b<nblk;b++)out.push(blocks[b][i]);
 for(var i=0;i<ecn;i++)for(var b=0;b<nblk;b++)out.push(ecb[b][i]);
 return {ver:ver,size:17+4*ver,cw:out};
}
function make(text){
 var q=build(text);if(!q)return null;
 var n=q.size,fm=funcMap(n,q.ver);
 var base=drawFunc(n,q.ver);
 var bits=[];for(var i=0;i<q.cw.length;i++)for(var b=7;b>=0;b--)bits.push((q.cw[i]>>b)&1);
 var bi=0,up=true,raw=[];
 for(var i=0;i<n;i++)raw.push(base[i].slice());
 for(var col=n-1;col>0;col-=2){
  if(col===6)col--;
  for(var k=0;k<n;k++){
   var row=up?n-1-k:k;
   for(var c2=0;c2<2;c2++){
    var cc=col-c2;
    if(!fm[row][cc]){raw[row][cc]=(bi<bits.length)?bits[bi++]:0}
   }
  }
  up=!up;
 }
 function pen(m){
  var s=0;
  for(var r=0;r<n;r++){var run=1;for(var c=1;c<n;c++){if(m[r][c]===m[r][c-1])run++;else{if(run>=5)s+=3+(run-5);run=1}}if(run>=5)s+=3+(run-5)}
  for(var c=0;c<n;c++){var run=1;for(var r=1;r<n;r++){if(m[r][c]===m[r-1][c])run++;else{if(run>=5)s+=3+(run-5);run=1}}if(run>=5)s+=3+(run-5)}
  for(var r=0;r<n-1;r++)for(var c=0;c<n-1;c++){var v=m[r][c];if(v===m[r][c+1]&&v===m[r+1][c]&&v===m[r+1][c+1])s+=3}
  var dark=0;for(var r=0;r<n;r++)for(var c=0;c<n;c++)dark+=m[r][c];
  var pct=Math.abs(dark*100/(n*n)-50);s+=Math.floor(pct/5)*10;
  return s;
 }
 var best=null,bs=1e9;
 for(var mk=0;mk<8;mk++){
  var mm=[];for(var r=0;r<n;r++)mm.push(raw[r].slice());
  for(var r=0;r<n;r++)for(var c=0;c<n;c++){
   if(fm[r][c])continue;
   var inv=false;
   switch(mk){
    case 0:inv=(r+c)%2===0;break;
    case 1:inv=r%2===0;break;
    case 2:inv=c%3===0;break;
    case 3:inv=(r+c)%3===0;break;
    case 4:inv=(Math.floor(r/2)+Math.floor(c/3))%2===0;break;
    case 5:inv=((r*c)%2+(r*c)%3)===0;break;
    case 6:inv=(((r*c)%2+(r*c)%3)%2)===0;break;
    case 7:inv=(((r+c)%2+(r*c)%3)%2)===0;break;
   }
   if(inv)mm[r][c]=mm[r][c]?0:1;
  }
  putFormat(mm,mk);
  var sc=pen(mm);
  if(sc<bs){bs=sc;best=mm}
 }
 return {size:n,m:best,ver:q.ver};
}
function toCanvas(text,px,quiet){
 var r=make(text);if(!r)return null;
 var q=quiet==null?4:quiet,n=r.size,total=(n+q*2)*px;
 var cv=document.createElement('canvas');cv.width=total;cv.height=total;
 var x=cv.getContext('2d');
 x.fillStyle='#fff';x.fillRect(0,0,total,total);
 x.fillStyle='#000';
 for(var i=0;i<n;i++)for(var j=0;j<n;j++){if(r.m[i][j])x.fillRect((j+q)*px,(i+q)*px,px,px)}
 return cv;
}
window.qrCanvas=toCanvas;
window.qrMake=make;
})();
