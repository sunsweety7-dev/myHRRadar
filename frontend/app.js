const ORDER = ["news", "ai", "labor", "weekly", "hiring"];
const DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DOW_KO = ["월", "화", "수", "목", "금", "토", "일"];
let state = { tab: "news", data: null, searchMode: false };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), 2600);
}

async function api(path, opts) {
  const res = await fetch(path, opts);
  const json = await res.json();
  if (json.status !== "success") throw new Error(json.message || "요청 실패");
  return json.data;
}

/* ---- 간단 Markdown 렌더러 (제목·목록·표·인용·링크·굵게) ---- */
function inline(s) {
  return esc(s)
    .replace(/\[((?:[^\[\]]|\[[^\]]*\])+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}
function md(text) {
  const lines = (text || "").split("\n");
  let html = "", list = null, table = [];
  const closeList = () => { if (list) { html += `</${list}>`; list = null; } };
  const flushTable = () => {
    if (!table.length) return;
    const rows = table.filter((r) => !/^\|\s*-/.test(r));
    html += "<table>" + rows.map((r, i) => {
      const cells = r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const tag = i === 0 ? "th" : "td";
      return "<tr>" + cells.map((c) => `<${tag}>${inline(c)}</${tag}>`).join("") + "</tr>";
    }).join("") + "</table>";
    table = [];
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    if (line.startsWith("|")) { closeList(); table.push(line); continue; }
    flushTable();
    let m;
    if ((m = line.match(/^(#{1,3}) (.*)/))) { closeList(); html += `<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`; }
    else if (line.startsWith("> ")) { closeList(); html += `<blockquote>${inline(line.slice(2))}</blockquote>`; }
    else if ((m = line.match(/^\s{2,}- (.*)/))) { html += `<div style="margin:2px 0 4px 6px;font-size:13px;color:#4a5568">${inline(m[1])}</div>`; }
    else if ((m = line.match(/^- (.*)/))) { if (list !== "ul") { closeList(); html += "<ul>"; list = "ul"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = line.match(/^\d+\. (.*)/))) { if (list !== "ol") { closeList(); html += "<ol>"; list = "ol"; } html += `<li>${inline(m[1])}</li>`; }
    else if (line.trim() === "") { closeList(); }
    else { closeList(); html += `<p>${inline(line)}</p>`; }
  }
  flushTable(); closeList();
  return html;
}

/* ---- 렌더링 ---- */
function renderHeader(d) {
  const mb = $("modeBadge");
  mb.textContent = d.mode === "LIVE" ? "법령 API LIVE" : "법령 API DEMO (LAW_OC 미설정)";
  mb.className = "badge " + (d.mode === "LIVE" ? "livekey" : "demo");
  const sb = $("schedBadge");
  sb.className = "badge " + (d.scheduler_running ? "live" : "off");
  sb.innerHTML = d.scheduler_running ? '<i class="dot"></i>24/7 Scheduler Active' : "Scheduler Stopped";

  const s = d.stats;
  $("stToday").textContent = s.today_new;
  const by = s.today_by_category || {};
  const names = { news: "뉴스", ai: "AI", hiring: "채용", prec: "판례", radar: "법령" };
  $("stTodaySub").textContent = Object.entries(by).map(([k, v]) => `${names[k] || k} ${v}`).join(" · ") || "아직 없음";
  $("stRed").textContent = s.red_open;
  $("stActions").textContent = s.actions_pending;
  $("stNext").textContent = s.next_job ? s.next_job.label : "-";
  $("stNextSub").textContent = s.next_job ? s.next_job.next_run : "";
}

function renderTabs(d) {
  $("tabs").innerHTML = ORDER.map((t) => {
    const b = d.briefings[t];
    return `<button class="tab ${state.tab === t && !state.searchMode ? "active" : ""}" data-t="${t}"><span class="n">${b.no}</span>${esc(b.name)}</button>`;
  }).join("");
  $("tabs").querySelectorAll(".tab").forEach((el) => el.onclick = () => { state.tab = el.dataset.t; state.searchMode = false; renderTabs(d); renderBrief(d); });
}

function renderBrief(d) {
  if (state.searchMode) return;
  const b = d.briefings[state.tab];
  if (!b.briefing) {
    $("briefMeta").textContent = `${b.desc}`;
    $("brief").innerHTML = `<div class="empty">아직 생성된 브리핑이 없습니다. 아래 Manual Control Panel에서 <b>${esc(b.name)}</b>을 실행해 보세요.</div>`;
    return;
  }
  $("briefMeta").textContent = `${b.desc} · 생성 ${b.briefing.created_at} · 저장: ${b.briefing.file_path}`;
  $("brief").innerHTML = md(b.briefing.body_md);
}

function renderRadar(d) {
  const icon = { red: "🔴", yellow: "🟡", green: "🟢" };
  $("radarList").innerHTML = d.radar.length ? d.radar.map((r) => `
    <li class="ri ${r.level}">
      <a href="${esc(r.link)}" target="_blank" rel="noopener">${icon[r.level] || ""} ${esc(r.title)}</a>
      <div class="s">${esc(r.summary)} · ${esc(r.source)}${r.meta.backfill ? " · 소급 수집" : ""}</div>
      <div class="regs">${(r.meta.regs || []).length ? "관련 사규: " + r.meta.regs.map(esc).join(", ") : "연결 사규 없음 (참고)"}</div>
    </li>`).join("") : '<li class="empty">감지된 변경이 없습니다. "법령 레이더" 실행으로 점검하세요.</li>';
}

function renderActions(d) {
  $("actionList").innerHTML = d.actions.length ? d.actions.map((a) => `
    <li class="ai ${a.status}">
      <div><div class="t">${a.level === "red" ? "🔴 " : ""}${esc(a.title)}</div>
      <div class="s">${esc(a.regulation)} · 기한 ${esc(a.due)} · ${esc(a.owner)}</div></div>
      <select data-id="${a.id}">
        ${["open", "doing", "done"].map((s) => `<option value="${s}" ${a.status === s ? "selected" : ""}>${{ open: "대기", doing: "진행", done: "완료" }[s]}</option>`).join("")}
      </select>
    </li>`).join("") : '<li class="empty">등록된 액션이 없습니다.</li>';
  $("actionList").querySelectorAll("select").forEach((sel) => sel.onchange = async () => {
    try { await api(`/api/actions/${sel.dataset.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: sel.value }) }); toast("액션 상태를 변경했습니다"); load(); }
    catch (e) { toast("변경 실패: " + e.message); }
  });
}

function renderOpsBanner(d) {
  const box = $("opsBanner");
  const list = d.alerts || [];
  const lb = $("llmBadge");
  if (lb) { lb.textContent = "AI 보강 " + (d.llm_mode || "-"); lb.className = "badge " + (String(d.llm_mode || "").startsWith("ON") ? "livekey" : "demo"); }
  if (!list.length) { box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  box.innerHTML = `<b>⚠️ 운영 점검 필요 ${list.length}건</b><ul>` + list.map((a) =>
    `<li>${a.level === "error" ? "✖" : "•"} ${esc(a.text)}</li>`).join("") + "</ul>";
}

function renderDueBanner(d) {
  const box = $("dueBanner");
  const list = d.due_soon || [];
  if (!list.length) { box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  box.innerHTML = `<b>⏰ 기한 7일 이내 액션 ${list.length}건</b><ul>` + list.map((a) =>
    `<li>${a.d_day === 0 ? "오늘 마감" : "D-" + a.d_day} · ${esc(a.title)} <span>(${esc(a.regulation)} · 기한 ${esc(a.due)} · ${esc(a.owner)})</span></li>`
  ).join("") + "</ul>";
}

function renderSchedule(d) {
  let html = '<div></div>' + DOW_KO.map((x) => `<div class="h">${x}</div>`).join("");
  for (const r of d.schedule) {
    html += `<div class="lbl">${esc(r.label)}<small>${r.time}${r.last_status ? " · 최근 " + (r.last_status === "success" ? "✔" : r.last_status === "error" ? "✖ 오류" : "…") : ""}</small></div>`;
    DOW.forEach((day) => {
      const on = r.dow === "*" || r.dow === day;
      html += `<div class="cell ${on ? "on " + r.group : ""} ${on && r.last_status === "error" ? "err" : ""}">${on ? "✓" : ""}</div>`;
    });
  }
  $("schedule").innerHTML = html;
}

function renderControls(d) {
  if ($("controls").childElementCount) return;
  $("controls").innerHTML = d.schedule.map((r) =>
    `<button class="${r.job === "radar" ? "primary" : ""}" data-job="${r.job}">${esc(r.label)}<small>${r.dow_ko} ${r.time} 자동</small></button>`).join("")
    + `<button data-job="__health">운영 상태 점검<small>ops-monitor</small></button>`;
  $("controls").querySelectorAll("button").forEach((btn) => btn.onclick = async () => {
    btn.disabled = true;
    try {
      if (btn.dataset.job === "__health") {
        const h = await api("/api/health");
        toast(h.healthy ? "정상: 스케줄러 가동 · 누락/오류 없음" : `점검 필요: 누락 ${h.missed_today.length}건 · 오류 ${h.errors.length}건`);
      } else {
        const r = await api(`/api/run/${btn.dataset.job}`, { method: "POST" });
        toast(`완료: ${r.summary || r.message}`);
        if (btn.dataset.job !== "radar") { state.tab = btn.dataset.job; state.searchMode = false; }
      }
      await load();
    } catch (e) { toast("실패: " + e.message); }
    finally { btn.disabled = false; }
  });
}

function renderLogs(d) {
  $("logs").innerHTML = d.logs.map((l) =>
    `<div><span class="ts">[${esc(l.ts)}]</span> ${esc(l.message)} <span class="loc">- ${esc(l.location)}(${esc(l.source)})</span></div>`).join("");
}

async function doSearch() {
  const q = $("q").value.trim();
  const cat = $("qCat").value, from = $("qFrom").value, to = $("qTo").value;
  if (!q && !cat && !from && !to) return;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (cat) params.set("category", cat);
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  let rows;
  try { rows = await api(`/api/search?${params}`); }
  catch (e) { toast("검색 실패: " + e.message); return; }
  const desc = [q && `"${q}"`, cat && `분류: ${$("qCat").selectedOptions[0].text}`,
    from && `${from} 이후`, to && `${to} 이전`].filter(Boolean).join(" · ");
  state.searchMode = true;
  renderTabs(state.data);
  $("briefMeta").textContent = `누적 DB 검색 결과 · ${desc} · ${rows.length}건`;
  $("brief").innerHTML = rows.length ? "<ol>" + rows.map((r) =>
    `<li><a href="${esc(r.link)}" target="_blank" rel="noopener">${esc(r.title)}</a> <span style="color:#6b7486;font-size:12px">· ${esc(r.category)} · ${esc(r.published || r.collected_at)} · ${esc(r.source)}${r.meta.backfill ? " · 소급 수집" : ""}</span>${(r.meta.regs || []).length ? `<div style="font-size:12px;color:#1f3a5f">🏷 ${r.meta.regs.map(esc).join(", ")}</div>` : ""}</li>`).join("") + "</ol>"
    : '<div class="empty">검색 결과가 없습니다.</div>';
}

async function load() {
  try {
    const d = await api("/api/dashboard");
    state.data = d;
    renderHeader(d); renderOpsBanner(d); renderDueBanner(d); renderTabs(d); renderBrief(d); renderRadar(d); renderActions(d);
    renderSchedule(d); renderControls(d); renderLogs(d);
  } catch (e) { toast("대시보드 로드 실패: " + e.message); }
}

$("qBtn").onclick = doSearch;
$("q").addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
load();
setInterval(load, 30000);
