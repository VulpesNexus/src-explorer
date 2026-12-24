/* Burnout viewport host — browser APIs, no external dependencies. */
(function (global) {
  'use strict';
  const modes = Object.freeze({
    '2d:portrait': {edition:'g2d',width:360,height:480},
    '2d:landscape': {edition:'g2l',width:320,height:240},
    '3d:portrait': {edition:'g3d',width:240,height:320},
    '3d:landscape': {edition:'g3d',width:320,height:240}
  });
  const keys = {ArrowUp:'up',KeyW:'up',Numpad8:'up',ArrowDown:'down',KeyS:'down',Numpad2:'down',ArrowLeft:'left',KeyA:'left',Numpad4:'left',ArrowRight:'right',KeyD:'right',Numpad6:'right',Enter:'fire',Space:'fire',Numpad5:'fire',F1:'softLeft',KeyQ:'softLeft',F2:'softRight',KeyE:'softRight',Escape:'softRight',Home:'cameraPrev',End:'cameraNext',KeyC:'cameraPrev',KeyV:'cameraNext',NumpadMultiply:'cameraPrev',Numpad1:'downLeft',Numpad3:'downRight',Numpad7:'upLeft',Numpad9:'upRight'};
  const css = `
    :host{display:block;width:100%;height:100%;min-width:0;min-height:0;color:var(--burnout-fg,#e1e5ea);font:12px/1.4 system-ui,sans-serif;color-scheme:dark}
    *{box-sizing:border-box}.root{height:100%;width:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden;background:var(--burnout-bg,#101216)}
    .bar{display:flex;align-items:center;gap:12px;min-height:42px;padding:6px 10px;flex-wrap:wrap;background:var(--burnout-toolbar,#202329);border-bottom:1px solid var(--burnout-border,#353940)}
    .name{font-weight:650;letter-spacing:.015em;white-space:nowrap}.spacer{flex:1}.group{display:flex;gap:2px;align-items:center;padding:2px;border:1px solid var(--burnout-border,#353940);border-radius:6px;background:var(--burnout-bg,#101216)}
    button{font:inherit;color:inherit;background:transparent;border:1px solid transparent;border-radius:4px;min-height:28px;padding:3px 10px;cursor:pointer;white-space:nowrap}button:hover:not(:disabled){background:var(--burnout-hover,#303640)}button[aria-pressed=true]{background:var(--burnout-selected,#384555);border-color:var(--burnout-border,#46505e);color:var(--burnout-active-fg,#fff)}button:focus-visible{outline:2px solid var(--burnout-accent,#82aaff);outline-offset:2px}button:disabled{opacity:.42;cursor:default}
    .full{display:flex;align-items:center;gap:6px}.full svg{width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
    .stage{position:relative;display:grid;place-items:center;flex:1;min-height:0;min-width:0;overflow:hidden;outline:none;background:var(--burnout-matte,#08090b)}.stage:focus-visible{box-shadow:inset 0 0 0 2px var(--burnout-accent,#82aaff)}canvas{display:block;max-width:100%;max-height:100%;background:#000;outline:none}.stage[data-renderer="2d"] canvas{image-rendering:pixelated}
    .message{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:24px;background:var(--burnout-matte,#08090b);color:var(--burnout-muted,#a6adb7);white-space:pre-line;pointer-events:none}.message[hidden]{display:none}
    .status{display:flex;gap:12px;justify-content:space-between;align-items:center;flex-wrap:wrap;padding:4px 10px;min-height:25px;color:var(--burnout-muted,#a6adb7);background:var(--burnout-toolbar,#202329);border-top:1px solid var(--burnout-border,#353940);font-size:11px}.root:fullscreen{width:100%;height:100%}
    @media(max-width:420px){.bar{gap:5px;padding:5px}.name{font-size:11px}.spacer{display:none}button{padding:3px 7px}.full span{display:none}}
  `;
  function mount(container, opts={}) {
    if (!(container instanceof HTMLElement)) throw new TypeError('A viewport container element is required.');
    if (typeof opts.createEngine !== 'function') throw new TypeError('createEngine adapter is required.');
    const host=document.createElement('div');host.style.cssText='width:100%;height:100%;min-height:0;min-width:0';container.append(host);
    const shadow=host.attachShadow({mode:'open'});
    shadow.innerHTML=`<style>${css}</style><section class="root" aria-label="Burnout game viewport"><div class="bar" role="toolbar" aria-label="Game presentation"><span class="name">Burnout</span><span class="spacer"></span><div class="group" role="group" aria-label="Edition"><button data-mode="2d">2D</button><button data-mode="3d">3D</button></div><div class="group" role="group" aria-label="Orientation"><button data-orientation="portrait">Portrait</button><button data-orientation="landscape">Landscape</button></div><button class="full" title="Toggle fullscreen"><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M6 2H2v4m8-4h4v4M2 10v4h4m8-4v4h-4"/></svg><span>Fullscreen</span></button></div><div class="stage" tabindex="0" role="region" aria-label="Game display"><div class="message" role="status">Loading…</div></div><div class="status"><span class="description"></span><span class="hint">Click the game to play</span></div></section>`;
    const root=shadow.querySelector('.root'),stage=shadow.querySelector('.stage'),message=shadow.querySelector('.message'),full=shadow.querySelector('.full'),desc=shadow.querySelector('.description'),hint=shadow.querySelector('.hint');
    const btns=[...shadow.querySelectorAll('[data-mode],[data-orientation]')];
    let active=null,canvas=null,engine=null,disposed=false,busy=false,visible=true,geometryVisible=true,paused=true,hostFullscreen=false;
    let queue=Promise.resolve();
    const held=new Map(), memory=new Map();
    const base=opts.storage || {getItem(k){try{return localStorage.getItem(k) ?? memory.get(k) ?? null}catch{return memory.get(k)??null}},setItem(k,v){memory.set(k,String(v));try{localStorage.setItem(k,String(v))}catch{}},removeItem(k){memory.delete(k);try{localStorage.removeItem(k)}catch{}}};
    const prefix=opts.storagePrefix || 'src.burnout.';
    function namespace(id){const p=prefix+'save.'+id+'.';return {getItem:k=>base.getItem(p+k),setItem:(k,v)=>base.setItem(p+k,String(v)),removeItem:k=>base.removeItem(p+k)}}
    function getPref(){try{return JSON.parse(base.getItem(prefix+'view')||'null')}catch{return null}}
    const pref=getPref();let desired={mode:opts.mode||pref?.mode||'2d',orientation:opts.orientation||pref?.orientation||'landscape'};
    if(!modes[desired.mode+':'+desired.orientation])desired={mode:'2d',orientation:'landscape'};
    function spec(mode,orientation){const m=modes[mode+':'+orientation];if(!m)throw new RangeError('Unknown Burnout presentation.');return {...m,mode,orientation}}
    function updateToolbar(){const s=active||spec(desired.mode,desired.orientation);for(const b of btns){b.setAttribute('aria-pressed',String(b.dataset.mode?s.mode===b.dataset.mode:s.orientation===b.dataset.orientation));b.disabled=busy||disposed}desc.textContent=`Burnout ${s.mode.toUpperCase()} · ${s.orientation[0].toUpperCase()+s.orientation.slice(1)} · ${s.width} × ${s.height}`;stage.dataset.renderer=s.mode;full.disabled=disposed||(!root.requestFullscreen&&!opts.setFullscreen);updateFull()}
    function isFull(){return hostFullscreen||document.fullscreenElement===host||shadow.fullscreenElement===root||document.fullscreenElement===root}
    function updateFull(){full.setAttribute('aria-pressed',String(isFull()));full.setAttribute('aria-label',isFull()?'Exit fullscreen':'Enter fullscreen');full.querySelector('span').textContent=isFull()?'Exit fullscreen':'Fullscreen'}
    function fit(){if(!canvas||!active)return;const w=stage.clientWidth,h=stage.clientHeight;if(w<=0||h<=0)return;let scale=Math.min(w/active.width,h/active.height);if(opts.integerScaling!==false&&active.mode==='2d'&&scale>=1)scale=Math.floor(scale);canvas.style.width=Math.floor(active.width*scale)+'px';canvas.style.height=Math.floor(active.height*scale)+'px'}
    function release(){for(const key of new Set(held.values()))engine?.keyUp?.(key);held.clear()}
    function updatePause(){const next=!(visible&&geometryVisible&&!document.hidden&&!disposed&&!busy);if(next===paused)return;paused=next;if(next){release();engine?.pause?.()}else engine?.resume?.()}
    function status(text){message.textContent=text||'';message.hidden=!text}
    function error(e){status('Unable to start this edition.\n'+(e?.message||String(e)));opts.onError?.(e)}
    function persist(){try{base.setItem(prefix+'view',JSON.stringify({mode:active.mode,orientation:active.orientation}))}catch{}}
    async function transition(mode,orientation){if(disposed)return false;const target=spec(mode,orientation);if(active?.mode===mode&&active?.orientation===orientation&&engine)return true;
      const same=!!engine&&active?.edition===target.edition;
      if(engine&&!same&&engine.canLeave&&!(await engine.canLeave(target)))return false;
      busy=true;release();updatePause();updateToolbar();status(same?'Changing orientation…':'Loading '+target.mode.toUpperCase()+'…');
      try{
        if(same){if(typeof engine.resize!=='function')throw new Error('The 3D adapter must support live orientation changes.');const previous=active;canvas.width=target.width;canvas.height=target.height;try{await engine.resize(target)}catch(e){canvas.width=previous.width;canvas.height=previous.height;try{await engine.resize(previous)}catch{}throw e}if(disposed)return false;active=target;}
        else{
          const old=engine;engine=null;if(old)await old.dispose?.();if(disposed)return false;canvas?.remove();canvas=document.createElement('canvas');canvas.width=target.width;canvas.height=target.height;canvas.setAttribute('aria-label','Burnout game canvas');stage.prepend(canvas);active=target;
          const created=await opts.createEngine({...target,canvas,storage:namespace(target.edition),onError:error,onExit:()=>opts.onExit?.()});if(!created||typeof created.dispose!=='function')throw new Error('Engine adapter must return a disposable engine.');if(disposed){await created.dispose();return false;}engine=created;engine.pause?.();paused=true;
        }
        desired={mode,orientation};persist();status('');opts.onChange?.({...active});return true;
      }catch(e){error(e);return false}finally{busy=false;updateToolbar();fit();updatePause();}
    }
    function select(mode,orientation){if(!modes[mode+':'+orientation])return Promise.reject(new RangeError('Unknown Burnout presentation.'));queue=queue.catch(()=>{}).then(()=>transition(mode,orientation));return queue}
    for(const b of btns)b.addEventListener('click',()=>{const s=active||desired;select(b.dataset.mode||s.mode,b.dataset.orientation||s.orientation).catch(error)});
    async function toggleFullscreen(){if(disposed)return false;try{if(opts.setFullscreen){const value=await opts.setFullscreen(!isFull(),host);hostFullscreen=typeof value==='boolean'?value:!isFull();}else if(isFull()){await document.exitFullscreen();}else{await root.requestFullscreen();}updateFull();fit();return isFull()}catch(e){opts.onError?.(e);return false}}
    full.addEventListener('click',toggleFullscreen);
    const fullscreenChange=()=>{updateFull();fit()};document.addEventListener('fullscreenchange',fullscreenChange);shadow.addEventListener('fullscreenchange',fullscreenChange);
    stage.addEventListener('pointerdown',e=>{stage.focus({preventScroll:true});if(e.target!==canvas||!engine||busy||paused||e.button!==0)return;let r=canvas.getBoundingClientRect(),x=(e.clientX-r.left)*canvas.width/r.width,y=(e.clientY-r.top)*canvas.height/r.height;if(engine.pointerActivate?.(x,y)){e.preventDefault();return;}let k=engine.softKeyAt?.(x,y);if(k){e.preventDefault();const target=engine;target.keyDown?.(k);setTimeout(()=>{if(engine===target)target.keyUp?.(k)},100);}});
    stage.addEventListener('pointermove',e=>{if(!canvas||e.target!==canvas)return;let r=canvas.getBoundingClientRect();let x=(e.clientX-r.left)*canvas.width/r.width,y=(e.clientY-r.top)*canvas.height/r.height;canvas.style.cursor=(engine?.hitAt?.(x,y)||engine?.softKeyAt?.(x,y))?'pointer':'';});
    stage.addEventListener('focus',()=>{hint.textContent='Arrows · Enter / Space · F1 / F2 · Home / End (3D)'});
    stage.addEventListener('blur',()=>{release();hint.textContent='Click the game to play'});
    stage.addEventListener('keydown',e=>{if(!engine||busy||paused||e.ctrlKey||e.altKey||e.metaKey)return;const k=keys[e.code];if(!k)return;if(k==='softRight'&&e.code==='Escape'&&isFull())return;e.preventDefault();e.stopPropagation();if(!held.has(e.code)){const already=[...held.values()].includes(k);held.set(e.code,k);if(!already)engine.keyDown?.(k)}});
    stage.addEventListener('keyup',e=>{const k=held.get(e.code);if(!k)return;e.preventDefault();e.stopPropagation();held.delete(e.code);if(![...held.values()].includes(k))engine?.keyUp?.(k)});
    const onBlur=()=>release(),onVisibility=()=>updatePause();window.addEventListener('blur',onBlur);document.addEventListener('visibilitychange',onVisibility);
    const ro=new ResizeObserver(()=>{geometryVisible=stage.clientWidth>0&&stage.clientHeight>0;fit();updatePause()});ro.observe(stage);
    const ready=select(desired.mode,desired.orientation);
    return {ready,select,toggleFullscreen,get state(){return active?{...active,fullscreen:isFull(),paused}:null},focus(){stage.focus({preventScroll:true})},setVisible(v){visible=!!v;updatePause()},notifyFullscreen(v){hostFullscreen=!!v;updateFull();fit()},async destroy(){if(disposed)return;disposed=true;release();updatePause();ro.disconnect();window.removeEventListener('blur',onBlur);document.removeEventListener('visibilitychange',onVisibility);document.removeEventListener('fullscreenchange',fullscreenChange);shadow.removeEventListener('fullscreenchange',fullscreenChange);if(isFull()){try{if(opts.setFullscreen)await opts.setFullscreen(false,host);else if(document.fullscreenElement)await document.exitFullscreen()}catch{}}try{await queue.catch(()=>{});await engine?.dispose?.()}finally{engine=null;host.remove()}}};
  }
  global.BurnoutViewport=Object.freeze({mount, modes});
})(globalThis);
