'use strict';
const $ = id => document.getElementById(id);
let active = null;
let pending = false;
let sequence = 0;
const retryAt = {analyze: 0, chat: 0};
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function seconds(value){if(value===null||value===undefined||value==='')return 0;const n=Number(value);const delay=Number.isFinite(n)?n:(Date.parse(String(value))-Date.now())/1000;return Number.isFinite(delay)?Math.min(86400,Math.max(0,Math.ceil(delay))):0;}
function remaining(kind){return Math.max(0,Math.ceil((retryAt[kind]-Date.now())/1000));}
function updateButtons(){
  const analyzeWait=remaining('analyze'), chatWait=remaining('chat');
  $('analyze').disabled=pending||analyzeWait>0;
  $('ask').disabled=pending||chatWait>0||!active;
  if(!pending){$('analyze').textContent=analyzeWait?'Try again in '+analyzeWait+'s':'Analyze repository →';$('ask').textContent=chatWait?'Try again in '+chatWait+'s':'Ask RepoMind →';}
  $('analyze-cooldown').textContent=analyzeWait?'You can retry repository analysis in '+analyzeWait+' seconds.':'';
  $('chat-cooldown').textContent=chatWait?'You can ask again in '+chatWait+' seconds. File exploration and repository analysis remain available.':'';
}
function cooldown(kind,value){const delay=seconds(value);if(delay)retryAt[kind]=Date.now()+delay*1000;updateButtons();}
async function request(path,body){
  const controller=new AbortController();let timedOut=false;
  const timeout=setTimeout(()=>{timedOut=true;controller.abort();},90000);
  try{
    const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:controller.signal});
    const data=await response.json().catch(()=>null);
    if(!response.ok){
      const detail=data&&data.detail;
      const fallback=response.status===401?'Sign in with GitHub on the full app to ask a question.':response.status===429?'Too many requests. Please wait before trying again.':response.status===503?'The service is temporarily busy. Please try again shortly.':'The request could not be completed. Check the input and try again.';
      const err=new Error(typeof detail==='string'?detail:detail&&typeof detail.message==='string'?detail.message:fallback);
      err.status=response.status;
      err.retryAfter=seconds(response.headers.get('Retry-After'))||seconds(data&&data.retry_after)||seconds(detail&&detail.retry_after)||([429,503].includes(response.status)?3:0);
      throw err;
    }
    if(!data||typeof data!=='object')throw new Error('The service returned an unreadable response. Please try again.');
    return data;
  }catch(err){
    if(timedOut){const error=new Error('This request took too long. Please try again; the repository may already be cached.');error.retryAfter=3;throw error;}
    if(err instanceof TypeError)throw new Error('Could not reach RepoMind. Check your connection and try again.');
    throw err;
  }finally{clearTimeout(timeout);}
}
function link(text,url){const a=el('a',text,'file');a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a;}
function repoURL(repo){return 'https://github.com/'+repo.split('/').map(encodeURIComponent).join('/');}
function fileURL(path){return repoURL(active.repository)+'/blob/'+encodeURIComponent(active.commit)+'/'+path.split('/').map(encodeURIComponent).join('/');}
function renderFiles(){if(!active)return;const q=$('filter').value.toLowerCase();$('files').replaceChildren(...active.paths.filter(p=>p.toLowerCase().includes(q)).map(p=>link(p,fileURL(p))));}
function render(d){
  active=d;$('results').hidden=false;$('repo-name').textContent=d.repository;$('description').textContent=d.description;$('github-link').href=repoURL(d.repository);
  $('stats').replaceChildren(...[['Files'+(d.truncated?' (partial)':''),d.files],['Stars',d.stars],['Forks',d.forks],['Branch',d.branch]].map(([label,value])=>{const n=el('div',undefined,'stat');n.append(el('small',label),el('strong',String(value)));return n;}));
  $('languages').replaceChildren(...d.languages.map(l=>{const row=el('div',undefined,'bar-row'),label=el('div',undefined,'bar-label'),track=el('div',undefined,'track'),fill=el('div',undefined,'fill');label.append(el('span',l.name),el('span',l.count+' files'));fill.style.width=(d.files?100*l.count/d.files:0)+'%';track.append(fill);row.append(label,track);return row;}));
  $('root').textContent=d.repository;$('modules').replaceChildren(...d.modules.map(m=>{const n=el('div',m.name,'module');n.append(el('small',m.count+' files'));return n;}));
  $('tech').replaceChildren(...(d.technologies.length?d.technologies:['No known markers detected']).map(t=>el('span',t,'tag')));
  $('filter').value='';renderFiles();$('answer').textContent='';$('sources').replaceChildren();$('chat-status').textContent='';$('answered-question').textContent='';
}
$('repo-form').addEventListener('submit',async event=>{
  event.preventDefault();if(pending||remaining('analyze'))return;
  const repository=$('repo').value.trim();if(!repository){$('status').textContent='Enter a public GitHub repository first.';return;}
  const id=++sequence;pending=true;updateButtons();$('analyze').textContent='Analyzing…';$('status').textContent='Reading GitHub repository…';
  try{const data=await request('/api/analyze',{repository});if(id!==sequence)return;render(data);$('status').textContent='Analysis complete.'+(data.truncated?' GitHub returned a partial tree.':'')+(data.paths_limited?' Explorer shows the first 400 paths.':'');}
  catch(error){if(id===sequence){$('status').textContent=error.message;cooldown('analyze',error.retryAfter);}}
  finally{if(id===sequence){pending=false;updateButtons();}}
});
$('example').addEventListener('click',()=>{if(pending||remaining('analyze'))return;$('repo').value='pallets/flask';$('repo-form').requestSubmit();});
$('filter').addEventListener('input',renderFiles);
$('chat-form').addEventListener('submit',async event=>{
  event.preventDefault();if(!active||pending||remaining('chat'))return;
  const question=$('question').value.trim();if(question.length<2){$('chat-status').textContent='Write a specific question about this repository.';return;}
  const id=++sequence;pending=true;updateButtons();$('ask').textContent='Preparing answer…';
  $('chat-status').textContent='Retrieving source evidence and requesting an AI answer. This can take up to a minute.';$('chat-status').removeAttribute('data-mode');
  $('answered-question').textContent='Your question: '+question;$('answer').textContent='';$('sources').replaceChildren();$('signin-help').hidden=true;
  try{
    const data=await request('/api/chat',{repository:active.repository,question});if(id!==sequence)return;
    $('chat-status').textContent=data.mode==='ai'?'AI answer · check the source files':'Source evidence · AI answer unavailable';$('chat-status').dataset.mode=data.mode;
    $('answer').textContent=(data.notice&&!data.answer.includes(data.notice)?data.notice+'\n\n':'')+data.answer;
    $('sources').replaceChildren(...data.sources.map(source=>link(source.path,source.url)));
    if(data.mode!=='ai')cooldown('chat',data.retry_after);
  }catch(error){if(id===sequence){$('chat-status').textContent=error.message;cooldown('chat',error.retryAfter);if(error.status===401)$('signin-help').hidden=false;}}
  finally{if(id===sequence){pending=false;updateButtons();}}
});
setInterval(updateButtons,1000);
updateButtons();
