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
function route(){version++;loading=false;wheelCount=0;const hash=location.hash||"#/";if(hash==="#/new")create();else if(/^#\/posts\/\d+$/.test(hash))detail(hash.split("/").pop()!);else{page=1;shell();load(false);}}
window.addEventListener("hashchange",route);
window.addEventListener("wheel",e=>{if(!more||loading||!app.querySelector("#more")||e.deltaY<=0||window.innerHeight+window.scrollY<document.documentElement.scrollHeight-3)return;const now=Date.now();if(now-lastWheel<300)return;lastWheel=now;wheelCount++;if(wheelCount>=2){wheelCount=0;load(true);}}, {passive:true});
route();
