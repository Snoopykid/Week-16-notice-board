type Post = {id:number;title:string;body:string;author:string;created_at:string;source_date?:string;forum_url?:string;body_source_url?:string;source_comments_status?:string;tags:string[];comments:CommentEntry[]};
type CommentEntry = {id:number;author:string;body:string;created_at:string};
type Page = {items:Post[];has_more:boolean;tags:string[]};
const app = document.querySelector<HTMLElement>("#app")!;
const sidebar = document.querySelector<HTMLElement>("#sidebar")!;
const menu = document.querySelector<HTMLButtonElement>("#menu")!;
const esc = (s:unknown) => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]!));
const date = (s:string) => new Date(s).toLocaleDateString("ko-KR");
async function api<T>(url:string, options?:RequestInit):Promise<T> {
  const response=await fetch(url,options);
  const data=await response.json().catch(() => null);
  if(!response.ok) throw new Error(data?.error || "요청을 처리하지 못했습니다.");
  return data as T;
}
const json=(data:unknown):RequestInit=>({method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
let page=1, query="", tag="", more=false, loading=false, wheelCount=0, lastWheel=0, version=0;
menu.onclick=()=>{const open=sidebar.classList.toggle("open");menu.setAttribute("aria-expanded",String(open));};
sidebar.addEventListener("click",e=>{if((e.target as HTMLElement).closest("a")){sidebar.classList.remove("open");menu.setAttribute("aria-expanded","false");}});
function shell(){app.innerHTML=`<div class="heading"><div><h1>포럼</h1><div class="subtitle">배움의 기록을 나누고, 함께 성장해요.</div></div><a class="primary" href="#/new">＋ 새 글 작성</a></div><div class="toolbar"><b>전체 글</b><form id="search"><input name="q" placeholder="제목 · 내용 · 작성자 검색" aria-label="게시글 검색"></form></div><div id="tags" class="tags"></div><div id="rows" class="rows"></div><p id="status" class="status" aria-live="polite"></p><button id="more" class="more" hidden>더 보기</button>`;
 const form=app.querySelector<HTMLFormElement>("#search")!;form.q.value=query;
 form.onsubmit=e=>{e.preventDefault();query=(new FormData(form).get("q") as string).trim();page=1;wheelCount=0;version++;load(false);};
 app.querySelector<HTMLButtonElement>("#more")!.onclick=()=>load(true);
}
async function load(append:boolean){
 if(loading)return; loading=true;const run=version;const status=app.querySelector<HTMLElement>("#status");if(!status){loading=false;return} status.textContent="불러오는 중…";
 try{
 const result=await api<Page>(`/api/posts?page=${page}&q=${encodeURIComponent(query)}&tag=${encodeURIComponent(tag)}`);
 if(run!==version || !app.querySelector("#rows")) return;
 more=result.has_more;
 const rows=app.querySelector<HTMLElement>("#rows")!;
 if(!append)rows.innerHTML="";
 rows.insertAdjacentHTML("beforeend",result.items.map(p=>`<div class="row"><div><a href="#/posts/${p.id}">${esc(p.title)}</a><div class="row-tags">${p.tags.map(t=>"#"+esc(t)).join("　")}</div></div><span>${esc(p.author)}</span><span class="date">${p.source_date ?? date(p.created_at)}</span></div>`).join(""));
 const tags=app.querySelector<HTMLElement>("#tags")!;
 tags.innerHTML=["",...result.tags].map(t=>`<button class="tag ${tag===t?"active":""}" data-tag="${esc(t)}">${t?"#"+esc(t):"전체"}</button>`).join("");
 tags.querySelectorAll<HTMLButtonElement>("button").forEach(b=>b.onclick=()=>{tag=b.dataset.tag||"";page=1;wheelCount=0;version++;load(false);});
 app.querySelector<HTMLButtonElement>("#more")!.hidden=!more;
 status.textContent=rows.children.length?(more?"목록 끝에서 아래로 휠을 2회 굴리거나 더 보기를 누르세요.":"마지막 게시글입니다."):"게시글이 없습니다.";
 if(more)page++;
 }catch(e){if(run===version)status.textContent=(e as Error).message;}finally{if(run===version)loading=false;else if(app.querySelector("#rows")){loading=false;load(false);}}
}
async function detail(id:string){
 app.innerHTML="<p>불러오는 중…</p>";
 try{const p=await api<Post>(`/api/posts/${id}`);if(location.hash!==`#/posts/${id}`)return;
 app.innerHTML=`<a class="back" href="#/">← 목록으로</a><div class="heading"><div><h1>${esc(p.title)}</h1><div class="muted">${esc(p.author)} · ${p.source_date ?? date(p.created_at)}</div></div><button class="secondary" disabled>AI 요약 · 준비 중</button></div><div class="tags">${p.tags.map(t=>`<span class="tag">#${esc(t)}</span>`).join("")}</div><div class="content">${esc(p.body)}</div>${sourceLink(p.forum_url,"포럼 원글")}${p.body_source_url!==p.forum_url?sourceLink(p.body_source_url,"본문 출처"):""}<h2>댓글</h2>${p.source_comments_status==="not_collected"?'<p class="muted">원문 댓글 미수집</p>':""}<div id="comments">${p.comments.map(commentHtml).join("")}</div><form id="comment"><label>작성자</label><input name="author" maxlength="80" required><label>댓글</label><textarea name="body" maxlength="5000" required></textarea><p class="error" role="alert"></p><button class="primary">댓글 등록</button></form>`;
 const form=app.querySelector<HTMLFormElement>("#comment")!;
 form.onsubmit=async e=>{e.preventDefault();const data=Object.fromEntries(new FormData(form));const error=form.querySelector<HTMLElement>(".error")!;try{const c=await api<CommentEntry>(`/api/posts/${id}/comments`,json(data));app.querySelector("#comments")!.insertAdjacentHTML("beforeend",commentHtml(c));form.reset();error.textContent="";}catch(err){error.textContent=(err as Error).message;}};
 }catch(e){app.innerHTML=`<a class="back" href="#/">← 목록으로</a><p class="error">${esc((e as Error).message)}</p>`;}
}
function sourceLink(value:string|undefined, label:string){
 if(!value)return "";
 const url=new URL(value);
 if(url.protocol!=="https:"&&url.protocol!=="http:")return "";
 return `<p><a class="back" href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">${label} ↗</a></p>`;
}
function commentHtml(c:CommentEntry){return `<div class="comment"><b>${esc(c.author)}</b> <small class="muted">${date(c.created_at)}</small><div>${esc(c.body)}</div></div>`;}
function create(){app.innerHTML=`<a class="back" href="#/">← 목록으로</a><h1>새 글 작성</h1><p class="subtitle">질문이나 배움의 기록을 남겨 주세요.</p><form id="create"><label>제목</label><input name="title" maxlength="200" required><label>작성자</label><input name="author" maxlength="80" required><label>본문</label><textarea name="body" maxlength="20000" required></textarea><label>태그</label><input name="tags" placeholder="쉼표로 구분해 입력"><p class="error" role="alert"></p><div class="actions"><button class="primary">게시글 저장</button><a class="secondary" href="#/">취소</a></div></form>`;
 const f=app.querySelector<HTMLFormElement>("#create")!;f.onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(f));try{const r=await api<{id:number}>("/api/posts",json({...d,tags:String(d.tags).split(",")}));location.hash=`#/posts/${r.id}`;}catch(err){f.querySelector<HTMLElement>(".error")!.textContent=(err as Error).message;}};
}
type ChatSummary = {id:number;title:string};
type ChatSource = {post_id:number;title:string;url:string;uses_test_comment?:boolean};
type ChatResult = {answer:string;status:string;sources:ChatSource[];search_query:string;
  logs:{stage:string;status:string;detail:string;duration_ms:number}[]};
type ChatTurn = {question:string;result:ChatResult};

async function loadChatHistory(){
  const target=document.querySelector<HTMLElement>("#chat-history")!;
  try{
    const chats=await api<ChatSummary[]>("/api/rag/chats");
    target.innerHTML=chats.length
      ? chats.map(chat=>`<a class="chat-history-link" href="#/chat/${chat.id}">${esc(chat.title)}</a>`).join("")
      : '<p class="side-empty">아직 대화가 없습니다</p>';
  }catch{
    target.textContent="이전 대화를 불러올 수 없습니다.";
  }
}

function chatTurn(turn:ChatTurn){
  const result=turn.result;
  const sources=result.sources.map(source=>
    `<li><a href="/#/posts/${source.post_id}">${esc(source.title)}</a>
      <small>글 #${source.post_id}${source.uses_test_comment ? " · 테스트 댓글 근거" : ""}</small></li>`).join("");
  const logs=result.logs.map(log=>`<li>${esc(log.stage)} · ${esc(log.status)} · ${log.duration_ms}ms<br><small>${esc(log.detail)}</small></li>`).join("");
  return `<article class="chat-turn"><h2>${esc(turn.question)}</h2>
    <p class="chat-answer">${esc(result.answer)}</p>
    ${sources ? `<h3>참고 게시글</h3><ul class="chat-sources">${sources}</ul>` : ""}
    <details class="chat-logs"><summary>작업 기록</summary>
      <p>검색 질문: <span class="chat-query">${esc(result.search_query)}</span></p><ol>${logs}</ol>
    </details></article>`;
}

async function chatPage(chatId?:number){
  const current=version;
  app.innerHTML=`<section class="chat-page"><h1>게시판 AI 도우미</h1>
    <p class="chat-scope"></p>
    <div id="chat-turns" aria-live="polite"></div>
    <form id="chat-form">
      <label for="chat-question">질문</label>
      <textarea id="chat-question" name="question" maxlength="1000" required rows="3"></textarea>
      <button class="primary" type="submit">질문 보내기</button>
      <p class="chat-status" role="status"></p>
    </form></section>`;
  const form=document.querySelector<HTMLFormElement>("#chat-form")!;
  const turns=document.querySelector<HTMLElement>("#chat-turns")!;
  const status=form.querySelector<HTMLElement>(".chat-status")!;
  const question=form.querySelector<HTMLTextAreaElement>("textarea")!;
  const send=form.querySelector<HTMLButtonElement>("button")!;
  const scope=app.querySelector<HTMLElement>(".chat-scope")!;
  void api<{indexed_posts:number;indexed_imported:number;imported_posts:number;has_test_comments:boolean}>("/api/rag/scope")
    .then(data=>{
      if(data.indexed_posts===0){scope.textContent="검색할 수 있는 게시글 색인이 없습니다.";return;}
      const full=data.indexed_imported===data.imported_posts && data.imported_posts>0;
      const label=full ? "수집 게시글 전체를 포함한" : "현재 색인에 포함된";
      scope.textContent=`${label} 게시글 ${data.indexed_posts}개에서 검색합니다.`
        +(data.has_test_comments ? " 테스트 댓글을 포함합니다." : "");
    })
    .catch(()=>{scope.textContent="현재 색인 범위를 불러오지 못했습니다.";});
  if(chatId){
    send.disabled=true;
    try{
      const previous=await api<{turns:ChatTurn[]}>(`/api/rag/chats/${chatId}`);
      if(version!==current)return;
      turns.innerHTML=previous.turns.map(chatTurn).join("");
      send.disabled=false;
    }catch(error){
      status.textContent=(error as Error).message;
      return;
    }
  }
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    const text=question.value.trim();
    if(!text||send.disabled)return;
    send.disabled=true;
    status.textContent="게시글을 검색하고 답변을 준비하고 있습니다.";
    try{
      const data=await api<{chat_id:number;result:ChatResult}>("/api/rag/ask",json({chat_id:chatId,question:text}));
      void loadChatHistory();
      if(version!==current)return;
      chatId=data.chat_id;
      history.replaceState(null,"",`#/chat/${chatId}`);
      turns.insertAdjacentHTML("beforeend",chatTurn({question:text,result:data.result}));
      if(data.result.status!=="error") question.value="";
      status.textContent="";
    }catch(error){
      status.textContent=(error as Error).message;
    }finally{
      send.disabled=false;
    }
  });
}

function route(){version++;loading=false;wheelCount=0;const hash=location.hash||"#/";
  if(hash==="#/chat")void chatPage();
  else if(/^#\/chat\/\d+$/.test(hash))void chatPage(Number(hash.split("/").pop()));
  else if(hash==="#/new")create();
  else if(/^#\/posts\/\d+$/.test(hash))detail(hash.split("/").pop()!);
  else{page=1;shell();load(false);}
}
window.addEventListener("hashchange",route);
window.addEventListener("wheel",e=>{if(!more||loading||!app.querySelector("#more")||e.deltaY<=0||window.innerHeight+window.scrollY<document.documentElement.scrollHeight-3)return;const now=Date.now();if(now-lastWheel<300)return;lastWheel=now;wheelCount++;if(wheelCount>=2){wheelCount=0;load(true);}}, {passive:true});
route();
void loadChatHistory();
