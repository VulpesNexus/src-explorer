/* Compact, game-specific JVM interpreter. Original classes are not rewritten. */
(function(g){'use strict';
const WIDE=Symbol('wide'), VOID=Symbol('void');
const s8=n=>(n<<24)>>24,s16=n=>(n<<16)>>16, i32=n=>n|0, f32=Math.fround, l64=n=>BigInt.asIntN(64,n), floatView=new DataView(new ArrayBuffer(4));
const typeCache=new Map();
function sig(s){if(typeCache.has(s))return typeCache.get(s);let i=1,a=[];while(s[i]!==')'){let p=i;while(s[i]==='[')i++;if(s[i]==='L')i=s.indexOf(';',i)+1;else i++;a.push(s.slice(p,i));}let r=s.slice(i+1);let o={a,r};typeCache.set(s,o);return o;}
const wide=t=>t==='J'||t==='D', def=t=>t==='J'?0n:(t[0]==='L'||t[0]==='['?null:0);
function mutf(bytes){let r='';for(let i=0;i<bytes.length;){let a=bytes[i++];if(a<128)r+=String.fromCharCode(a);else if(a<224)r+=String.fromCharCode(((a&31)<<6)|(bytes[i++]&63));else r+=String.fromCharCode(((a&15)<<12)|((bytes[i++]&63)<<6)|(bytes[i++]&63));}return r;}
function parseClass(bytes){const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.length);let p=0;const u1=()=>v.getUint8(p++),u2=()=>{let x=v.getUint16(p);p+=2;return x},u4=()=>{let x=v.getUint32(p);p+=4;return x},take=n=>{let x=bytes.subarray(p,p+n);p+=n;return x};if(u4()!==0xcafebabe)throw Error('Invalid class');u2();u2();let cp=Array(u2());for(let i=1;i<cp.length;i++){let k=u1();switch(k){case 1:cp[i]=[k,mutf(take(u2()))];break;case 3:cp[i]=[k,u4()|0];break;case 4:cp[i]=[k,v.getFloat32(p)];p+=4;break;case 5:cp[i]=[k,v.getBigInt64(p)];p+=8;i++;break;case 6:cp[i]=[k,v.getFloat64(p)];p+=8;i++;break;case 7:case 8:cp[i]=[k,u2()];break;case 9:case 10:case 11:case 12:cp[i]=[k,u2(),u2()];break;default:throw Error('Unknown CP '+k);}}const utf=n=>cp[n][1],cl=n=>n?utf(cp[n][1]):null;let flags=u2(),name=cl(u2()),sup=cl(u2()),ifs=Array.from({length:u2()},()=>cl(u2()));let fields=[],methods=new Map(),resolved=[];const attrs=()=>{let a=[];for(let n=u2();n--;){let k=utf(u2()),len=u4();a.push([k,take(len)]);}return a};for(let n=u2();n--;){let flag=u2(),nm=utf(u2()),d=utf(u2()),at=attrs(),val=def(d);for(let [k,b] of at)if(k==='ConstantValue'){let c=cp[new DataView(b.buffer,b.byteOffset,b.length).getUint16(0)];val=c[0]===8?utf(c[1]):c[1];}fields.push({flag,nm,d,val,key:name+'.'+nm+':'+d});}for(let n=u2();n--;){let flag=u2(),nm=utf(u2()),d=utf(u2()),at=attrs(),m={flag,nm,d,cls:name,sig:sig(d)};for(let [k,b] of at)if(k==='Code'){let w=new DataView(b.buffer,b.byteOffset,b.length),q=0;const a2=()=>{let x=w.getUint16(q);q+=2;return x};m.max=a2();m.locals=a2();let len=w.getUint32(q);q+=4;m.code=b.subarray(q,q+len);m.view=new DataView(m.code.buffer,m.code.byteOffset,m.code.length);q+=len;m.ex=Array.from({length:a2()},()=>[a2(),a2(),a2(),cl(a2())]);}methods.set(nm+d,m);}for(let i=1;i<cp.length;i++){let c=cp[i];if(!c)continue;let [k,a,b]=c;if(k>=9&&k<=11){let t=cp[b];resolved[i]={cls:cl(a),nm:utf(t[1]),d:utf(t[2])};let r=resolved[i];r.key=r.cls+'.'+r.nm+':'+r.d;if(k!==9)r.sig=sig(r.d);}else if(k===7)resolved[i]={className:cl(i)};else if(k===8)resolved[i]=utf(a);else resolved[i]=a;}return {name,sup,ifs,fields,methods,cp:resolved,raw:cp,init:0};}
const parent={ 'java/lang/RuntimeException':'java/lang/Exception','java/lang/Exception':'java/lang/Throwable','java/lang/Error':'java/lang/Throwable','java/lang/NullPointerException':'java/lang/RuntimeException','java/lang/ArithmeticException':'java/lang/RuntimeException','java/lang/IndexOutOfBoundsException':'java/lang/RuntimeException','java/lang/ArrayIndexOutOfBoundsException':'java/lang/IndexOutOfBoundsException','java/lang/NegativeArraySizeException':'java/lang/RuntimeException','java/lang/IllegalArgumentException':'java/lang/RuntimeException','java/lang/ClassCastException':'java/lang/RuntimeException','java/io/IOException':'java/lang/Exception','java/io/EOFException':'java/io/IOException','javax/microedition/rms/RecordStoreException':'java/lang/Exception','javax/microedition/rms/RecordStoreNotFoundException':'javax/microedition/rms/RecordStoreException','java/io/DataInputStream':'java/io/InputStream','java/io/ByteArrayInputStream':'java/io/InputStream','javax/microedition/lcdui/game/GameCanvas':'javax/microedition/lcdui/Canvas','com/nokia/mid/ui/FullCanvas':'javax/microedition/lcdui/Canvas','javax/microedition/lcdui/Canvas':'javax/microedition/lcdui/Displayable'};
const ex=(c,msg)=>({$java:true,$c:c,msg});
const npe=()=>ex('java/lang/NullPointerException');
function check(a,i){if(a==null)throw npe();if(i<0||i>=a.length)throw ex('java/lang/ArrayIndexOutOfBoundsException',String(i));}
function arr(t,n){if(n<0)throw ex('java/lang/NegativeArraySizeException');if(n>10000000)throw Error('Array too large');switch(t){case 'Z':case 'B':return new Int8Array(n);case 'C':return new Uint16Array(n);case 'S':return new Int16Array(n);case 'I':return new Int32Array(n);case 'F':return new Float32Array(n);case 'D':return new Float64Array(n);case 'J':return new BigInt64Array(n);default:return Array(n).fill(null);}}
const primitive=['','','','','Z','C','F','D','B','S','I','J'];
const introArrays=new Set(['g2d/a.p:[I','g2l/a.p:[I','g3d/b.o:[I']);
const menuClasses=new Set(['g2d/a','g2l/a','g3d/b']);
// Native equivalent of g3d/g.h()V. Preserve Java's signed shift, mask,
// integer overflow, exact blend weights, and temporal framebuffer update.
function blendFrame(current,previous){for(let i=0;i<current.length;i++){let a=(current[i]>>2)&0x3f3f3f3f,b=(previous[i]>>2)&0x3f3f3f3f;previous[i]=current[i]=(a+b+b+b)|0;}}
function menuView(menu){if(!menu)return null;return {id:menu.$f[menu.$c+'.b:I'],menu,labels:menu.$f[menu.$c+'.a:[Ljava/lang/String;']?.slice()||[],rows:[],arrows:[]};}
const menuRenderers=new Set(['g2d/g','g2l/g','g3d/j']);
const platformClasses=new Set(['g2d/d','g2l/c','g3d/e']);
// Collect actual rectangles from the game's menu renderer. No per-screen coordinate table.
function captureMenu(vm,t,m,args){
 if(menuRenderers.has(m.cls)&&m.nm==='h'&&m.d==='()V')vm.presentMenu=menuView(args[0]);
 const current=vm.presentMenu,caller=t.frames.at(-1);
 // Styles 6/7 reserve the up/down arrow strips. Register a hit only when
 // the original renderer really draws the corresponding arrow sprite.
 if(current&&platformClasses.has(m.cls)&&m.nm==='a'&&m.d==='(III)V'&&menuRenderers.has(caller?.m.cls)&&caller.m.nm==='h'&&caller.m.d==='()V'){
  const id=args[2],region=current.arrowRegion;
  const expected=m.cls==='g3d/e'?[102,101]:[299,298];
  if(region&&id===expected[region.style-6]){const {x,y,w,h,style}=region;const width=Math.min(w,Math.max(32,h*2));current.arrows.push({x:x+(w-width)/2,y,w:width,h,key:style===6?'up':'down'});current.arrowRegion=null;}
 }
 if(!menuClasses.has(m.cls)||m.nm!=='a')return;
 if(current&&args[1]===current.menu&&m.d.startsWith('(L')&&m.d.endsWith(')Z')&&args[2]===null&&(args[3]===6||args[3]===7)&&menuRenderers.has(caller?.m.cls)&&caller.m.nm==='h'){
  const [x,y,w,h]=args.slice(4,8);current.arrowRegion={x,y,w,h,style:args[3]};
 }
 if(m.d==='(ILjava/lang/String;IIII)V'&&platformClasses.has(t.frames.at(-1)?.m.cls)){
  let [,index,label,style,x,y,anchor]=args;if(m.cls==='g3d/b')index=t.frames.at(-1).l[2];
  if((index===0||index===1)&&label) (vm.presentSoftKeys??=[]).push({index,label,style,x,y,anchor});
 }
 if(!vm.presentMenu||!m.d.startsWith('(L')||!m.d.endsWith(')Z')||args.length<8||args[3]!==8||args[1]!==vm.presentMenu.menu)return;
 const item=args[2],items=args[1].$f[args[1].$c+'.a:Ljava/util/Vector;']?.values;
 const index=items?.indexOf(item)??-1;if(index<0||item.$f[item.$c+'.a:I']===-1)return;
 const [x,y,w,h]=args.slice(4,8);if(w>0&&h>0)vm.presentMenu.rows.push({index,x,y,w,h});
}

class VM {
 constructor(files,native){this.classes=new Map();this.statics=new Map();this.threads=[];this.native=native;this.time=()=>Date.now();this.stats={instructions:0,frames:0,exceptions:0};this.error=null;this.trace=[];for(let [name,b] of files)if(name.endsWith('.class')){let c=parseClass(b);this.classes.set(c.name,c);for(let f of c.fields)if(f.flag&8)this.statics.set(f.key,f.val);}}
 classOf(o){if(o==null)throw npe();return typeof o==='string'?'java/lang/String':o.$c||'java/lang/Object';}
 isA(a,b){if(!b||a===b||b==='java/lang/Object')return true;while(a){let c=this.classes.get(a);if(c?.ifs.some(i=>this.isA(i,b)))return true;a=c?.sup||parent[a];if(a===b)return true;}return false;}
 lookup(c,n,d){while(c){let cl=this.classes.get(c);let m=cl?.methods.get(n+d);if(m)return m;c=cl?.sup||parent[c];}return null;}
 newObject(c){let o={$c:c,$f:Object.create(null)};for(let k=c;k;){let cl=this.classes.get(k);if(!cl)break;for(let f of cl.fields)if(!(f.flag&8))o.$f[f.key]=def(f.d);k=cl.sup;}return o;}
 pushFrame(t,m,args){let l=Array(m.locals).fill(null),i=0,j=0;if(!(m.flag&8))l[i++]=args[j++];for(let a of m.sig.a){l[i++]=args[j++];if(wide(a))l[i++]=WIDE;}t.frames.push({m,l,s:[],pc:0,last:0});}
 spawn(c,n,d,args){let m=this.lookup(c,n,d);if(!m)throw Error('No entry method '+c+'.'+n+d);let t={frames:[],wake:0,wait:null};this.pushFrame(t,m,args);this.threads.push(t);return t;}
 ensure(t,c){let cl=this.classes.get(c);if(!cl||cl.init)return true;if(cl.sup&&!this.ensure(t,cl.sup))return false;cl.init=1;let m=cl.methods.get('<clinit>()V');if(m){this.pushFrame(t,m,[]);return false;}return true;}
 call(t,ref,kind,args){let owner=ref.cls;if(kind===0xb6||kind===0xb9){owner=this.classOf(args[0]);}let m=this.lookup(owner,ref.nm,ref.d);if(m?.code){
 if(m.cls==='g3d/g'&&m.nm==='h'&&m.d==='()V'&&m.code.length===82){if(this.statics.get('g3d/g.p:I')===this.statics.get('g3d/g.q:I')){let a=this.statics.get('g3d/g.b:[I'),b=this.statics.get('g3d/g.c:[I');if(a&&b&&a.length===b.length){blendFrame(a,b);this.stats.fastBlendFrames=(this.stats.fastBlendFrames||0)+1;return;} }else return;}
 // Omit the separate phone-camera help row in 3D. This call site is in
 // the original Help builder (menu 22), immediately after string ID 48.
 // Do not suppress other empty or nonselectable menu rows.
 if(m.cls==='g3d/j'&&m.nm==='a'&&m.d==='(Lg3d/c;)V'){
  const f=t.frames.at(-1);
  if(f?.m.cls==='g3d/b'&&f.m.nm==='c'&&f.m.d==='(I)V'&&f.last===1060&&f.l[1]===22&&args[0].$f['g3d/j.b:I']===22)return VOID;
 }
 captureMenu(this,t,m,args);
 // The original skid-mark builder resets its logical count before each simulation update.
 // Restrict only this particular mesh to the active strips, including zero.
 if(m.cls==='g3d/a'&&m.d==='()V'&&(m.nm==='a'||m.nm==='b')){let o=args[0],mesh=o.$f['g3d/a.a:Ljavax/microedition/m3g/Mesh;'];if(mesh)mesh.activeStrips=m.nm==='b'?0:o.$f['g3d/a.a:I'];}
 if(menuClasses.has(m.cls)){
  // Last original intro image was the Paradise advertisement. Prevent the first-run ad text menu too.
  if(m.d==='()V'&&m.nm===(m.cls==='g3d/b'?'j':'i')){this.statics.set(m.cls+(m.cls==='g3d/b'?'.e:Z':'.d:Z'),0);}
  if(m.nm==='c'&&m.d==='(I)V'&&args[1]===45)args[1]=17;

 }
 this.pushFrame(t,m,args);return VOID;}let r=this.native(t,ref,args,kind,this);return r;}
 invoke(t,ref,op,f){let a=ref.sig.a,args=Array(a.length+(op===0xb8?0:1));for(let i=a.length-1;i>=0;i--){if(wide(a[i]))f.s.pop();args[i+(op===0xb8?0:1)]=f.s.pop();}if(op!==0xb8){args[0]=f.s.pop();if(args[0]==null)throw npe();}let r=this.call(t,ref,op,args);if(r&&typeof r.then==='function'){t.wake=Infinity;r.then(value=>{if(ref.sig.r!=='V'){f.s.push(value);if(wide(ref.sig.r))f.s.push(WIDE);}t.wake=0;},e=>{this.error=e;console.error(e);});}else if(r!==VOID&&ref.sig.r!=='V'){f.s.push(r);if(wide(ref.sig.r))f.s.push(WIDE);}}
 fieldKey(ref){let c=this.classes.get(ref.cls);while(c){let f=c.fields.find(f=>f.nm===ref.nm&&f.d===ref.d);if(f)return f.key;c=this.classes.get(c.sup);}return ref.key;}
 unwind(t,e){this.stats.exceptions++;while(t.frames.length){let f=t.frames.at(-1);let h=f.m.ex.find(x=>f.last>=x[0]&&f.last<x[1]&&this.isA(e.$c,x[3]));if(h){f.s=[e];f.pc=h[2];return;}t.frames.pop();}throw Error('Uncaught '+e.$c+': '+(e.msg||''));}
 run(t,limit){let count=0;while(t.frames.length&&count<limit&&t.wake<=this.time()){let f=t.frames.at(-1),{m,l,s}=f,b=m.code,v=m.view,cp=this.classes.get(m.cls).cp;let p=f.pc;if(m.cls==='g3d/b'&&m.nm==='e'&&m.d==='()V'&&p===95&&b[95]===3&&b[96]===59){let a=this.statics.get('g3d/g.b:[I'),z=this.statics.get('g3d/g.c:[I');if(a&&z&&a.length===z.length){z.set(a);l[0]=a.length;p=f.pc=121;}}if(m.cls==='g3d/g'&&m.nm==='a'&&m.d==='(I)I'&&p===287&&b[287]===3&&b[288]===62&&b[289]===29&&b[290]===178&&cp[v.getUint16(291)]?.key==='g3d/g.b:[I'&&b[297]===178&&cp[v.getUint16(298)]?.key==='g3d/g.c:[I'&&b[301]===178&&cp[v.getUint16(302)]?.key==='g3d/g.b:[I'&&b[306]===79&&b[310]===167&&310+v.getInt16(311)===289){let a=this.statics.get('g3d/g.b:[I'),z=this.statics.get('g3d/g.c:[I');if(a instanceof Int32Array&&z instanceof Int32Array&&a.length===z.length){z.set(a);l[3]=a.length;p=f.pc=313;this.stats.fastEffectCopies=(this.stats.fastEffectCopies||0)+1;}}let op=b[p++];f.last=f.pc;const pop=()=>s.pop(),push=x=>s.push(x),pw=()=>{s.pop();return s.pop()},ww=x=>{s.push(x,WIDE)},u2=()=>{let x=v.getUint16(p);p+=2;return x},off=()=>{let x=v.getInt16(p);p+=2;return f.last+x},ret=(x,w=false,none=false)=>{t.frames.pop();f.onReturn?.();let z=t.frames.at(-1);if(z&&!none){z.s.push(x);if(w)z.s.push(WIDE);}},bin=fn=>{let y=pop(),x=pop();push(fn(x,y))},bw=fn=>{let y=pw(),x=pw();ww(fn(x,y))};let a,x,y,k,r,i;try{
 switch(op){
 case 0:break;case 1:push(null);break;case 2:case 3:case 4:case 5:case 6:case 7:case 8:push(op-3);break;case 9:case 10:ww(BigInt(op-9));break;case 11:case 12:case 13:push(op-11);break;case 14:case 15:ww(op-14);break;case 16:push(s8(b[p++]));break;case 17:push(s16(u2()));break;case 18:push(cp[b[p++]]);break;case 19:push(cp[u2()]);break;case 20:ww(cp[u2()]);break;
 case 21:case 23:case 25:push(l[b[p++]]);break;case 22:case 24:ww(l[b[p++]]);break;
 case 26:case 27:case 28:case 29:push(l[op-26]);break;case 30:case 31:case 32:case 33:ww(l[op-30]);break;case 34:case 35:case 36:case 37:push(l[op-34]);break;case 38:case 39:case 40:case 41:ww(l[op-38]);break;case 42:case 43:case 44:case 45:push(l[op-42]);break;
 case 46:case 47:case 48:case 49:case 50:case 51:case 52:case 53:i=pop();a=pop();check(a,i);if(op===47||op===49)ww(a[i]);else push(a[i]);break;
 case 54:case 56:case 58:l[b[p++]]=pop();break;case 55:case 57:i=b[p++];l[i]=pw();l[i+1]=WIDE;break;
 case 59:case 60:case 61:case 62:l[op-59]=pop();break;case 63:case 64:case 65:case 66:l[op-63]=pw();l[op-62]=WIDE;break;case 67:case 68:case 69:case 70:l[op-67]=pop();break;case 71:case 72:case 73:case 74:l[op-71]=pw();l[op-70]=WIDE;break;case 75:case 76:case 77:case 78:l[op-75]=pop();break;
 case 79:case 80:case 81:case 82:case 83:case 84:case 85:case 86:x=op===80||op===82?pw():pop();i=pop();a=pop();check(a,i);a[i]=x;break;
 case 87:pop();break;case 88:pop();pop();break;case 89:push(s.at(-1));break;case 90:x=pop();y=pop();s.push(x,y,x);break;case 91:x=pop();y=pop();a=pop();s.push(x,a,y,x);break;case 92:s.push(s.at(-2),s.at(-1));break;case 93:y=pop();x=pop();a=pop();s.push(x,y,a,x,y);break;case 94:y=pop();x=pop();a=pop();k=pop();s.push(x,y,k,a,x,y);break;case 95:x=pop();y=pop();s.push(x,y);break;
 case 96:bin((x,y)=>(x+y)|0);break;case 97:bw((x,y)=>l64(x+y));break;case 98:bin((x,y)=>f32(x+y));break;case 99:bw((x,y)=>x+y);break;case 100:bin((x,y)=>(x-y)|0);break;case 101:bw((x,y)=>l64(x-y));break;case 102:bin((x,y)=>f32(x-y));break;case 103:bw((x,y)=>x-y);break;case 104:bin(Math.imul);break;case 105:bw((x,y)=>l64(x*y));break;case 106:bin((x,y)=>f32(x*y));break;case 107:bw((x,y)=>x*y);break;case 108:bin((x,y)=>{if(!y)throw ex('java/lang/ArithmeticException');return (x/y)|0});break;case 109:bw((x,y)=>{if(!y)throw ex('java/lang/ArithmeticException');return l64(x/y)});break;case 110:bin((x,y)=>f32(x/y));break;case 111:bw((x,y)=>x/y);break;case 112:bin((x,y)=>{if(!y)throw ex('java/lang/ArithmeticException');return (x%y)|0});break;case 113:bw((x,y)=>l64(x%y));break;case 114:bin((x,y)=>f32(x%y));break;case 115:bw((x,y)=>x%y);break;case 116:push(-pop()|0);break;case 117:ww(l64(-pw()));break;case 118:push(f32(-pop()));break;case 119:ww(-pw());break;
 case 120:bin((x,y)=>x<<y);break;case 121:y=pop();ww(l64(pw()<<BigInt(y&63)));break;case 122:bin((x,y)=>x>>y);break;case 123:y=pop();ww(pw()>>BigInt(y&63));break;case 124:bin((x,y)=>(x>>>y)|0);break;case 125:y=pop();ww(l64(BigInt.asUintN(64,pw())>>BigInt(y&63)));break;case 126:bin((x,y)=>x&y);break;case 127:bw((x,y)=>x&y);break;case 128:bin((x,y)=>x|y);break;case 129:bw((x,y)=>x|y);break;case 130:bin((x,y)=>x^y);break;case 131:bw((x,y)=>x^y);break;case 132:i=b[p++];l[i]=(l[i]+s8(b[p++]))|0;break;
 case 133:ww(BigInt(pop()|0));break;case 134:push(f32(pop()));break;case 135:ww(pop());break;case 136:push(Number(BigInt.asIntN(32,pw())));break;case 137:push(f32(Number(pw())));break;case 138:ww(Number(pw()));break;case 139:push(toInt(pop()));break;case 140:ww(BigInt(Math.trunc(pop())||0));break;case 141:ww(pop());break;case 142:push(toInt(pw()));break;case 143:ww(BigInt(Math.trunc(pw())||0));break;case 144:push(f32(pw()));break;case 145:push(s8(pop()));break;case 146:push(pop()&65535);break;case 147:push(s16(pop()));break;case 148:y=pw();x=pw();push(x<y?-1:x>y?1:0);break;case 149:case 150:y=pop();x=pop();push(isNaN(x)||isNaN(y)?(op===149?-1:1):x<y?-1:x>y?1:0);break;case 151:case 152:y=pw();x=pw();push(isNaN(x)||isNaN(y)?(op===151?-1:1):x<y?-1:x>y?1:0);break;
 case 153:case 154:case 155:case 156:case 157:case 158:k=off();x=pop();if([x===0,x!==0,x<0,x>=0,x>0,x<=0][op-153])p=k;break;case 159:case 160:case 161:case 162:case 163:case 164:case 165:case 166:k=off();y=pop();x=pop();if([x===y,x!==y,x<y,x>=y,x>y,x<=y,x===y,x!==y][op-159])p=k;break;case 167:p=off();break;
 case 170:case 171:{p=(p+3)&~3;k=v.getInt32(p);p+=4;x=pop();if(op===170){let lo=v.getInt32(p),hi=v.getInt32(p+4);p+=8;if(x>=lo&&x<=hi)k=v.getInt32(p+(x-lo)*4);}else{let n=v.getInt32(p);p+=4;for(let j=0;j<n;j++,p+=8)if(v.getInt32(p)===x){k=v.getInt32(p+4);break;}}p=f.last+k;break;}
 case 172:case 174:case 176:ret(pop());break;case 173:case 175:ret(pw(),true);break;case 177:ret(null,false,true);break;
 case 178:case 179:r=cp[u2()];if(!this.ensure(t,r.cls)){continue;}k=this.fieldKey(r);if(op===178){x=this.statics.has(k)?this.statics.get(k):this.native(t,r,[],op,this);if(wide(r.d))ww(x);else push(x);}else {x=wide(r.d)?pw():pop();if(introArrays.has(k)&&x?.length===2)x=x.slice(0,1);this.statics.set(k,x);}break;
 case 180:case 181:r=cp[u2()];k=this.fieldKey(r);if(op===180){a=pop();if(a==null)throw npe();x=a.$f[k];if(wide(r.d))ww(x);else push(x);}else{x=wide(r.d)?pw():pop();a=pop();if(a==null)throw npe();a.$f[k]=x;}break;
 case 182:case 183:case 184:case 185:r=cp[u2()];if(op===185)p+=2;if(op===184&&!this.ensure(t,r.cls))continue;f.pc=p;this.invoke(t,r,op,f);break;
 case 187:r=cp[u2()].className;if(!this.ensure(t,r))continue;push(this.newObject(r));break;case 188:x=b[p++];push(arr(primitive[x],pop()));break;case 189:u2();push(arr('L',pop()));break;case 190:a=pop();if(a==null)throw npe();push(a.length);break;case 191:a=pop();if(a==null)throw npe();a.$java=true;throw a;
 case 192:r=cp[u2()].className;break;case 193:r=cp[u2()].className;a=pop();push(a!=null&&this.isA(this.classOf(a),r)?1:0);break;case 194:case 195:pop();break;
 case 196:{let q=b[p++];i=u2();if(q===132){l[i]=(l[i]+s16(u2()))|0;}else if(q===21||q===23||q===25)push(l[i]);else if(q===22||q===24)ww(l[i]);else if(q===54||q===56||q===58)l[i]=pop();else if(q===55||q===57){l[i]=pw();l[i+1]=WIDE;}else throw Error('wide '+q);break;}
 case 197:r=cp[u2()].className;k=b[p++];a=Array(k);for(i=k-1;i>=0;i--)a[i]=pop();{const build=j=>{let z=arr(r[j+1],a[j]);if(j+1<k)for(let n=0;n<z.length;n++)z[n]=build(j+1);return z};push(build(0));}break;
 case 198:case 199:k=off();a=pop();if((a==null)===(op===198))p=k;break;case 200:p=f.last+v.getInt32(p);break;
 default:throw Error('Unsupported opcode '+op);
 }f.pc=p;count++;}catch(e){if(e?.$java){this.unwind(t,e);continue;}e.message+=' @ '+m.cls+'.'+m.nm+m.d+':'+f.last+' opcode '+op;throw e;}}
 this.stats.instructions+=count;return count;}
 tick(ms=10){let end=performance.now()+ms;try{do{let worked=0;for(let t of [...this.threads])if(t.wake<=this.time())worked+=this.run(t,20000);this.threads=this.threads.filter(t=>t.frames.length);if(!worked)break;}while(performance.now()<end);}catch(e){this.error=e;console.error(e);throw e;}}
}
function toInt(n){return isNaN(n)?0:n>=2147483647?2147483647:n<=-2147483648?-2147483648:n|0;}
g.BurnoutVM={VM,VOID,ex,mutf,floatView,l64,blendFrame};})(globalThis);
