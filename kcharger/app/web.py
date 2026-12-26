"""K+CHARGER 전기차 충전소 Ingress 웹 UI (aiohttp)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from aiohttp import web

from .const import ADDON_VERSION, now_kst

if TYPE_CHECKING:
    from .main import KChargerAddonService

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0" />
<title>K+CHARGER 전기차 충전소</title>
<style>
  :root {
    --bg: #f4f7fb; --card: #ffffff; --card-2: #eef3fa; --text: #162133; --muted: #5f6f86;
    --border: #dce5f2; --primary: #2563eb; --primary-soft: rgba(37,99,235,0.12);
    --green: #16a34a; --green-soft: rgba(22,163,74,0.13);
    --amber: #d97706; --amber-soft: rgba(217,119,6,0.14);
    --red: #dc2626; --red-soft: rgba(220,38,38,0.12);
    --shadow: 0 2px 10px rgba(15,23,42,0.06);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0f172a; --card: #1e293b; --card-2: #273549; --text: #f1f5f9; --muted: #94a3b8;
      --border: #334155; --primary: #60a5fa; --primary-soft: rgba(96,165,250,0.16);
      --green: #4ade80; --green-soft: rgba(74,222,128,0.15);
      --amber: #fbbf24; --amber-soft: rgba(251,191,36,0.15);
      --red: #f87171; --red-soft: rgba(248,113,113,0.15);
      --shadow: 0 2px 12px rgba(0,0,0,0.32);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.45;
  }
  .wrap { max-width: 960px; margin: 0 auto; padding: 14px 12px 48px; }
  header {
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;
    margin-bottom: 12px;
  }
  h1 { margin: 0; font-size: 1.18rem; display: flex; align-items: center; gap: 7px; }
  .sub { font-size: 0.77rem; color: var(--muted); margin-top: 2px; }
  .actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .pill {
    display: inline-flex; align-items: center; gap: 4px; padding: 3px 9px; border-radius: 999px;
    font-size: 0.73rem; font-weight: 700; background: var(--card-2); color: var(--muted);
    border: 1px solid var(--border);
  }
  .pill.ok { background: var(--green-soft); color: var(--green); border-color: transparent; }
  .pill.warn { background: var(--amber-soft); color: var(--amber); border-color: transparent; }
  .pill.err { background: var(--red-soft); color: var(--red); border-color: transparent; }
  .btn {
    border: none; border-radius: 10px; padding: 8px 13px; font-size: 0.84rem; font-weight: 700;
    cursor: pointer; background: var(--primary); color: #fff;
  }
  .btn:disabled { opacity: 0.55; cursor: not-allowed; }
  .btn.secondary { background: var(--card); color: var(--text); border: 1px solid var(--border); }
  .btn.danger { background: var(--red-soft); color: var(--red); }
  .btn.sm { padding: 5px 10px; font-size: 0.78rem; }

  .charging-banner {
    display: none; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    background: var(--green-soft); border: 2px solid var(--green); border-radius: 13px;
    padding: 11px 14px; margin-bottom: 12px; color: var(--green); font-weight: 800;
  }
  .charging-banner.show { display: flex; }

  .summary-grid {
    display: grid; grid-template-columns: repeat(2, 1fr); gap: 9px; margin-bottom: 14px;
  }
  @media (min-width: 600px) { .summary-grid { grid-template-columns: repeat(4, 1fr); } }
  .stat-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 11px 13px; box-shadow: var(--shadow);
  }
  .stat-lbl { font-size: 0.74rem; color: var(--muted); font-weight: 700; }
  .stat-val { font-size: 1.32rem; font-weight: 800; margin-top: 2px; }
  .stat-val.green { color: var(--green); }
  .stat-val.amber { color: var(--amber); }
  .stat-val.blue { color: var(--primary); }
  .stat-sub { font-size: 0.72rem; color: var(--muted); margin-top: 2px; }

  .tabs { display: flex; gap: 6px; margin-bottom: 14px; flex-wrap: wrap; }
  .tab-btn {
    flex: 1; min-width: 82px; border: 1px solid var(--border); background: var(--card); color: var(--muted);
    padding: 9px 8px; border-radius: 11px; font-size: 0.82rem; font-weight: 800; cursor: pointer;
  }
  .tab-btn.active { background: var(--primary); color: #fff; border-color: var(--primary); }
  .tab-panel { display: none; }
  .tab-panel.active { display: block; }

  .card {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px; box-shadow: var(--shadow); margin-bottom: 12px;
  }
  .station-head {
    display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap;
    margin-bottom: 8px;
  }
  .station-title { font-size: 1.02rem; font-weight: 800; }
  .station-addr { font-size: 0.8rem; color: var(--muted); margin-top: 2px; }
  .charger-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(145px, 1fr)); gap: 8px; margin-top: 10px;
  }
  .charger-chip {
    border: 1px solid var(--border); border-radius: 10px; padding: 9px 10px; background: var(--card-2);
  }
  .charger-chip.available { border-color: var(--green); background: var(--green-soft); }
  .charger-chip.charging { border-color: var(--amber); background: var(--amber-soft); }
  .charger-chip.offline { border-color: var(--red); background: var(--red-soft); }
  .ch-no { font-weight: 800; font-size: 0.88rem; }
  .ch-meta { font-size: 0.74rem; color: var(--muted); margin-top: 2px; }
  .ch-st { font-size: 0.8rem; font-weight: 800; margin-top: 4px; }
  .ch-st.available { color: var(--green); }
  .ch-st.charging { color: var(--amber); }
  .ch-st.offline { color: var(--red); }

  .toolbar { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; margin-bottom: 10px; }
  input[type="text"], input[type="month"] {
    padding: 8px 11px; border-radius: 10px; border: 1px solid var(--border);
    background: var(--card); color: var(--text); font-size: 0.88rem;
  }
  input[type="text"] { flex: 1; min-width: 160px; }

  .chart-wrap {
    display: flex; align-items: flex-end; gap: 10px; height: 196px; padding: 14px 10px 8px;
    background: var(--card-2); border-radius: 12px; overflow-x: auto; margin-top: 8px;
  }
  .bar-col {
    flex: 1; min-width: 78px; display: flex; flex-direction: column; align-items: center;
    justify-content: flex-end; height: 100%; cursor: pointer;
  }
  .bar-val { font-size: 0.72rem; font-weight: 800; color: var(--primary); margin-bottom: 4px; white-space: nowrap; }
  .bar-fill {
    width: 30px; border-radius: 6px 6px 0 0; background: var(--primary); min-height: 4px;
    transition: height 0.25s;
  }
  .bar-fill.cost { background: var(--green); }
  .bar-col.selected .bar-fill { outline: 2px solid var(--amber); }
  .bar-lbl { font-size: 0.73rem; color: var(--text); margin-top: 5px; font-weight: 800; }
  .bar-sub { font-size: 0.68rem; color: var(--muted); font-weight: 700; white-space: nowrap; margin-top: 1px; }

  table.hist-tbl { width: 100%; border-collapse: collapse; font-size: 0.81rem; margin-top: 8px; }
  table.hist-tbl th, table.hist-tbl td {
    padding: 8px 6px; border-bottom: 1px solid var(--border); text-align: left;
  }
  table.hist-tbl th { color: var(--muted); font-size: 0.75rem; }
  table.hist-tbl tr:hover { background: var(--card-2); }

  .notice-box {
    background: var(--amber-soft); border: 1px solid var(--amber); border-radius: 12px;
    padding: 11px 13px; font-size: 0.81rem; margin-bottom: 12px;
  }
  .log-box {
    background: #0b1220; color: #cbd5e1; font-family: ui-monospace, Consolas, monospace;
    font-size: 0.75rem; padding: 10px; border-radius: 10px; max-height: 360px; overflow-y: auto;
    white-space: pre-wrap; word-break: break-all;
  }
  .empty { text-align: center; color: var(--muted); padding: 26px 12px; font-size: 0.88rem; }
  .toast {
    position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%);
    background: #111827; color: #fff; padding: 9px 16px; border-radius: 999px;
    font-size: 0.83rem; font-weight: 700; opacity: 0; pointer-events: none; transition: opacity 0.2s;
    z-index: 999;
  }
  .toast.show { opacity: 1; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>⚡ K+CHARGER 충전소 <span class="pill" id="verPill">v1.1.0</span></h1>
      <div class="sub" id="updatedSub">마지막 조회: 확인 중...</div>
    </div>
    <div class="actions">
      <span class="pill" id="mqttPill">MQTT 확인 중</span>
      <button class="btn sm" id="btnRefresh">🔄 지금 새로고침</button>
      <button class="btn secondary sm" id="btnBackHome">🏠 홈으로</button>
    </div>
  </header>

  <div class="charging-banner" id="chargingBanner">
    <span>⚡ 진행중인 충전이 있습니다!</span>
    <span style="font-size:0.78rem; font-weight:600;">binary_sensor.kcharger_charging = ON</span>
  </div>

  <section class="summary-grid" id="summaryGrid"></section>

  <nav class="tabs">
    <button class="tab-btn active" data-tab="stations">⚡ 단골 충전소</button>
    <button class="tab-btn" data-tab="history">📊 이용내역 · 통계</button>
    <button class="tab-btn" data-tab="search">🔍 충전소 검색</button>
    <button class="tab-btn" data-tab="logs">⚙️ 안내 · 로그</button>
  </nav>

  <section class="tab-panel active" id="tab-stations">
    <div id="stationsList"></div>
  </section>

  <section class="tab-panel" id="tab-history">
    <div class="card">
      <div class="toolbar">
        <input type="month" id="histMonthInput" />
        <button class="btn sm" id="btnFetchMonth">📅 이 달 조회</button>
        <button class="btn secondary sm" id="btnFetchRecent6">📚 최근 6개월 수집</button>
        <div style="flex:1;"></div>
        <button class="btn secondary sm" id="btnChartMode">막대 기준: 충전량</button>
      </div>
      <div style="font-size:0.78rem; color:var(--muted);">
        월 막대를 클릭하면 아래에서 해당 월의 상세 충전 내역(충전일시·충전기·Wh·금액)을 확인할 수 있습니다.
      </div>
      <div class="chart-wrap" id="monthlyChart"></div>
      <table class="hist-tbl" id="monthlySummaryTbl"></table>
    </div>
    <div class="card">
      <strong id="detailMonthTitle" style="font-size:0.95rem;">월별 상세 이용내역</strong>
      <div id="historyDetailBox"></div>
    </div>
  </section>

  <section class="tab-panel" id="tab-search">
    <div class="card">
      <div class="toolbar">
        <input type="text" id="searchInput" placeholder="충전소명 또는 지역 입력 (예: 정관, 두산위브)" />
        <button class="btn" id="btnSearch">검색</button>
      </div>
      <div style="font-size:0.79rem; color:var(--muted);">
        검색 결과에서 <strong>+ 단골 추가</strong>를 누르면 애드온 모니터링 목록과 MQTT 센서에 자동으로 추가됩니다.
      </div>
    </div>
    <div id="searchResults"></div>
  </section>

  <section class="tab-panel" id="tab-logs">
    <div class="notice-box">
      <strong>⚠️ 서버 부하 방지 및 사용 책임 안내</strong><br />
      • 본 애드온은 개인 스마트홈용 비공식 연동 도구이며, 사용에 따른 모든 책임은 사용자 본인에게 있습니다.<br />
      • 대상 서버(<code>kcharger.net</code>)에 부하를 주지 않도록 <strong>자동 조회 주기는 300분(5시간) 이상</strong>을 권장하며, 필요 시 <strong>🔄 지금 새로고침</strong> 또는 MQTT 버튼(<code>button.kcharger_refresh</code>)으로 수동 갱신하세요.<br />
      • 현재 설정: <span id="cfgSummary">확인 중...</span>
    </div>
    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <strong>실시간 로그</strong>
        <button class="btn secondary sm" id="btnReloadLogs">새로고침</button>
      </div>
      <div class="log-box" id="logBox"></div>
    </div>
  </section>
</div>
<div class="toast" id="toast"></div>

<script>
let appData = null;
let chartMode = "wh"; // "wh" | "cost"
let selectedMonth = new Date().toISOString().slice(0, 7);
let userPickedMonth = false;
document.getElementById("histMonthInput").value = selectedMonth;

function esc(s) {
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}
function numFmt(n) {
  return Number(n || 0).toLocaleString("ko-KR");
}
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2600);
}
async function api(url, opts) {
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function hideParentHaIngressHeader() {
  try {
    if (!window.top || window.top === window) return;
    const ua = (navigator.userAgent || "") + " " + (window.top.navigator?.userAgent || "");
    const haEl = window.top.document.querySelector("home-assistant");
    const isAdmin = haEl?.hass?.user?.is_admin;
    const isHaApp =
      /home\s*assistant/i.test(ua) ||
      Boolean(window.top.externalApp) ||
      Boolean(window.top.webkit?.messageHandlers?.externalBus);
    if (!isHaApp && isAdmin !== false) return;

    const isAndroidApp = isHaApp && /android/i.test(ua);
    let safeTopExpr = "max(var(--safe-area-inset-top, 0px), env(safe-area-inset-top, 0px))";
    try {
      const probe = window.top.document.createElement("div");
      probe.style.cssText = `position:fixed;top:0;left:0;visibility:hidden;pointer-events:none;padding-top:${safeTopExpr};`;
      window.top.document.body.appendChild(probe);
      const px = parseFloat(window.top.getComputedStyle(probe).paddingTop) || 0;
      probe.remove();
      if (px <= 0 && isAndroidApp) safeTopExpr = "36px";
    } catch (e) {}

    const css = `
      .toolbar, header, .header, .mdc-top-app-bar, ha-menu-button, .title {
        display: none !important; height: 0 !important; min-height: 0 !important; padding: 0 !important; margin: 0 !important;
      }
      .content, main, .mdc-top-app-bar--fixed-adjust {
        padding-top: 0 !important; margin-top: 0 !important; top: 0 !important; height: 100dvh !important; max-height: 100dvh !important;
      }
      iframe {
        padding-top: ${safeTopExpr} !important; box-sizing: border-box !important; margin-top: 0 !important; top: 0 !important; height: 100dvh !important; max-height: 100dvh !important; background: var(--primary-background-color, #ffffff) !important;
      }
    `;

    const injectIntoRoot = (root) => {
      if (!root || root.querySelector("#kcharger-hide-ha-header")) return;
      const st = window.top.document.createElement("style");
      st.id = "kcharger-hide-ha-header";
      st.textContent = css;
      root.appendChild(st);
    };

    const applyFromFrame = () => {
      let node = window.frameElement;
      if (!node) return false;
      for (let depth = 0; depth < 8 && node; depth++) {
        const root = node.getRootNode ? node.getRootNode() : null;
        const host = root && root.host ? root.host : null;
        const hostTag = (host?.tagName || "").toLowerCase();
        if (hostTag === "home-assistant-main" || hostTag === "home-assistant") break;
        if (root && root !== window.top.document) {
          injectIntoRoot(root);
          root.querySelectorAll("hass-subpage, ha-top-app-bar-fixed, hass-tabs-subpage").forEach(el => {
            if (el.shadowRoot) injectIntoRoot(el.shadowRoot);
          });
        }
        const nodeTag = (node.tagName || "").toLowerCase();
        if (node.shadowRoot && (nodeTag.includes("subpage") || nodeTag.includes("app-bar") || nodeTag.includes("ingress"))) {
          injectIntoRoot(node.shadowRoot);
        }
        node = node.parentElement || host;
      }
    };

    let tries = 0;
    const tick = () => {
      applyFromFrame();
      if (++tries < 6) setTimeout(tick, 300);
    };
    tick();
  } catch (e) {}
}
hideParentHaIngressHeader();

document.getElementById("btnBackHome").addEventListener("click", () => {
  const target = "/home-bubble/home";
  try {
    if (window.top && window.top !== window) {
      window.top.history.pushState(null, "", target);
      window.top.dispatchEvent(new Event("location-changed"));
      return;
    }
  } catch (e) {}
  window.location.href = target;
});

document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "logs") loadLogs();
  });
});

function renderHistory(hist) {
  const monthly = (hist && hist.monthly) || [];
  const detailMap = (hist && hist.months_detail) || {};
  const chartEl = document.getElementById("monthlyChart");
  const tblEl = document.getElementById("monthlySummaryTbl");

  if (!monthly.length) {
    chartEl.innerHTML = '<div class="empty" style="width:100%;">아직 조회된 이용내역이 없습니다. 위에서 <strong>이 달 조회</strong> 또는 <strong>최근 6개월 수집</strong>을 눌러주세요.</div>';
    tblEl.innerHTML = "";
    document.getElementById("historyDetailBox").innerHTML = '<div class="empty">내역 없음</div>';
    return;
  }

  if (!userPickedMonth && !detailMap[selectedMonth]) {
    selectedMonth = monthly[monthly.length - 1].month;
    document.getElementById("histMonthInput").value = selectedMonth;
  }

  const maxVal = Math.max(1, ...monthly.map(m => chartMode === "wh" ? (m.total_wh || 0) : (m.total_cost_won || 0)));
  chartEl.innerHTML = monthly.map(m => {
    const v = chartMode === "wh" ? (m.total_wh || 0) : (m.total_cost_won || 0);
    const h = v > 0 ? Math.max(10, Math.round((v / maxVal) * 105)) : 4;
    const kwhTxt = `${Number(m.total_kwh || 0).toFixed(1)}kWh`;
    const costCntTxt = `${numFmt(m.total_cost_won || 0)}원 (${m.count || 0}회)`;
    return `
      <div class="bar-col ${m.month === selectedMonth ? "selected" : ""}" data-ym="${esc(m.month)}">
        <div class="bar-val">${esc(kwhTxt)}</div>
        <div class="bar-fill ${chartMode === "cost" ? "cost" : ""}" style="height:${h}px;"></div>
        <div class="bar-lbl">${esc(m.month.slice(2))}</div>
        <div class="bar-sub">${esc(costCntTxt)}</div>
      </div>
    `;
  }).join("");

  chartEl.querySelectorAll(".bar-col").forEach(col => {
    col.addEventListener("click", () => {
      userPickedMonth = true;
      selectedMonth = col.dataset.ym;
      document.getElementById("histMonthInput").value = selectedMonth;
      renderHistory(hist);
    });
  });

  tblEl.innerHTML = `
    <thead><tr><th>월</th><th>횟수</th><th>충전량 (Wh / kWh)</th><th>금액</th></tr></thead>
    <tbody>
      ${[...monthly].reverse().map(m => `
        <tr data-ym="${esc(m.month)}" style="cursor:pointer; ${m.month === selectedMonth ? "background:var(--primary-soft);" : ""}">
          <td><strong>${esc(m.month)}</strong></td>
          <td>${m.count}회</td>
          <td>${numFmt(m.total_wh)} Wh <span style="color:var(--muted);">(${m.total_kwh} kWh)</span></td>
          <td><strong>${numFmt(m.total_cost_won)}원</strong></td>
        </tr>
      `).join("")}
    </tbody>
  `;
  tblEl.querySelectorAll("tbody tr").forEach(tr => {
    tr.addEventListener("click", () => {
      userPickedMonth = true;
      selectedMonth = tr.dataset.ym;
      document.getElementById("histMonthInput").value = selectedMonth;
      renderHistory(hist);
    });
  });

  const hasMonth = Object.prototype.hasOwnProperty.call(detailMap, selectedMonth);
  const entry = detailMap[selectedMonth] || { records: [] };
  const recs = entry.records || [];
  document.getElementById("detailMonthTitle").textContent = `📋 ${selectedMonth} 상세 이용내역 (${recs.length}건)`;
  const detEl = document.getElementById("historyDetailBox");
  if (!hasMonth) {
    detEl.innerHTML = `<div class="empty">아직 <strong>${esc(selectedMonth)}</strong> 데이터를 조회하지 않았습니다.<br/>위에서 <strong>📅 이 달 조회</strong> 버튼을 눌러 불러오세요.</div>`;
    return;
  }
  if (!recs.length) {
    detEl.innerHTML = '<div class="empty">해당 월의 충전 이용내역이 없습니다.</div>';
    return;
  }
  detEl.innerHTML = `
    <table class="hist-tbl">
      <thead><tr><th>충전일시</th><th>충전기</th><th>충전량 / 금액</th></tr></thead>
      <tbody>
        ${recs.map(r => `
          <tr>
            <td>
              <div>${esc(r.start_time || "-")}</div>
              ${r.end_time ? `<div style="font-size:0.74rem; color:var(--muted);">~ ${esc(r.end_time)}</div>` : ""}
              ${r.duration ? `<div style="font-size:0.73rem; color:var(--muted);">${esc(r.duration)}</div>` : ""}
            </td>
            <td>
              <div><strong>${r.charger_no ? esc(r.charger_no) + "번" : "-"}</strong></div>
              <div style="font-size:0.75rem; color:var(--muted);">${esc(r.station_name || "")}</div>
            </td>
            <td>
              <div><strong>${numFmt(r.wh)} Wh</strong></div>
              <div style="color:var(--primary); font-weight:700;">${numFmt(r.cost_won)}원</div>
              ${r.pay_type ? `<div style="font-size:0.72rem; color:var(--muted);">${esc(r.pay_type)}</div>` : ""}
            </td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
}

function renderAll(d) {
  appData = d;
  document.getElementById("verPill").textContent = "v" + d.version;
  const s = d.summary || {};
  const hist = d.history || {};
  const curM = hist.current_month || {};

  document.getElementById("updatedSub").textContent =
    `마지막 조회: ${s.last_updated_kst || "아직 조회 전"} (${s.login_mode || "-"}) · 다음 자동: ${d.next_sync_kst || "-"}`;

  const mp = document.getElementById("mqttPill");
  mp.textContent = d.mqtt_connected ? "MQTT 연결됨" : "MQTT 미연결";
  mp.className = "pill " + (d.mqtt_connected ? "ok" : "err");

  const refBtn = document.getElementById("btnRefresh");
  refBtn.disabled = !!d.sync_in_progress;
  refBtn.textContent = d.sync_in_progress ? `⏳ ${d.sync_status_text || "조회 중..."}` : "🔄 지금 새로고침";

  document.getElementById("chargingBanner").classList.toggle("show", !!s.charging);

  document.getElementById("cfgSummary").textContent =
    `자동 조회 ${d.sync_interval_minutes > 0 ? d.sync_interval_minutes + "분" : "수동 전용"} · 요청 지연 ${d.request_delay_seconds}초+지터 · 수동 쿨다운 ${d.manual_cooldown_seconds}초`;

  document.getElementById("summaryGrid").innerHTML = `
    <div class="stat-card">
      <div class="stat-lbl">🟢 사용가능 / 전체</div>
      <div class="stat-val green">${s.total_available || 0} / ${s.total_chargers || 0}대</div>
      <div class="stat-sub">단골 ${s.station_count || 0}곳 · 사용중 ${s.total_charging || 0}대</div>
    </div>
    <div class="stat-card">
      <div class="stat-lbl">💰 보유캐시</div>
      <div class="stat-val blue">${s.cash !== null && s.cash !== undefined ? numFmt(s.cash) + "원" : "-"}</div>
      <div class="stat-sub">${s.login_mode || "-"}</div>
    </div>
    <div class="stat-card">
      <div class="stat-lbl">🔌 내 차량 충전</div>
      <div class="stat-val ${s.charging ? "green" : ""}">${s.charging ? "충전중 ⚡" : "대기"}</div>
      <div class="stat-sub">${s.charging ? "진행중인 충전 있음" : "진행중인 충전 없음"}</div>
    </div>
    <div class="stat-card">
      <div class="stat-lbl">📊 ${esc(curM.month || "당월")} 충전</div>
      <div class="stat-val amber">${numFmt(curM.total_cost_won || 0)}원</div>
      <div class="stat-sub">${numFmt(curM.total_wh || 0)} Wh (${curM.count || 0}회)</div>
    </div>
  `;

  const stations = s.stations || [];
  const listEl = document.getElementById("stationsList");
  if (!stations.length) {
    listEl.innerHTML = '<div class="card empty">등록된 단골 충전소가 없습니다.<br/>상단 <strong>🔍 충전소 검색</strong> 탭에서 충전소를 추가하거나, 애드온 설정에 K+CHARGER 계정을 입력해 주세요.</div>';
  } else {
    listEl.innerHTML = stations.map(st => {
      const avail = st.available_count || 0;
      const tot = st.total_count || 0;
      const badgeCls = avail > 0 ? "ok" : "err";
      const srcLbl = st.source === "account_favorite" ? "계정 단골" : "수동 추가";
      return `
        <div class="card">
          <div class="station-head">
            <div>
              <div class="station-title">${esc(st.name)} <span class="pill">${srcLbl}</span></div>
              <div class="station-addr">${esc(st.address || "")} ${st.operating_hours ? "· " + esc(st.operating_hours) : ""} ${st.use_type ? "· " + esc(st.use_type) : ""}</div>
            </div>
            <div style="display:flex; gap:6px; align-items:center;">
              <span class="pill ${badgeCls}">사용가능 ${avail} / ${tot}대</span>
              ${st.source === "manual" ? `<button class="btn danger sm del-fav-btn" data-sid="${esc(st.sid)}">삭제</button>` : ""}
            </div>
          </div>
          <div class="charger-grid">
            ${(st.chargers || []).map(ch => `
              <div class="charger-chip ${esc(ch.status_category)}">
                <div class="ch-no">#${esc(ch.charger_no || "-")}</div>
                <div class="ch-meta">${esc(ch.type || "")} ${ch.capacity_kw ? esc(ch.capacity_kw) + "kW" : ""} · ${esc(ch.connector || "")}</div>
                <div class="ch-st ${esc(ch.status_category)}">${esc(ch.status)}</div>
              </div>
            `).join("")}
          </div>
        </div>
      `;
    }).join("");

    listEl.querySelectorAll(".del-fav-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        await api(`./api/favorites/${encodeURIComponent(btn.dataset.sid)}`, { method: "DELETE" });
        showToast("단골 충전소에서 삭제했습니다.");
        await loadData();
      });
    });
  }

  renderHistory(hist);
}

async function loadData() {
  const d = await api("./api/data");
  renderAll(d);
  if (d.sync_in_progress) setTimeout(loadData, 2000);
}

async function loadLogs() {
  const d = await api("./api/logs");
  document.getElementById("logBox").textContent = (d.logs || [])
    .map(l => `[${l.time}] [${l.level}] ${l.message}`).join("\n");
}

document.getElementById("btnRefresh").addEventListener("click", async () => {
  try {
    const res = await api("./api/refresh", { method: "POST" });
    showToast(res.message || "상태 새로고침을 시작했습니다.");
    await loadData();
  } catch (e) { showToast(e.message); }
});

document.getElementById("histMonthInput").addEventListener("change", e => {
  if (!e.target.value) return;
  userPickedMonth = true;
  selectedMonth = e.target.value;
  if (appData) renderHistory(appData.history);
});

document.getElementById("btnChartMode").addEventListener("click", () => {
  chartMode = chartMode === "wh" ? "cost" : "wh";
  document.getElementById("btnChartMode").textContent = chartMode === "wh" ? "막대 기준: 충전량" : "막대 기준: 금액";
  if (appData) renderHistory(appData.history);
});

document.getElementById("btnFetchMonth").addEventListener("click", async () => {
  const ym = document.getElementById("histMonthInput").value;
  if (!ym) return showToast("조회할 월을 선택하세요.");
  userPickedMonth = true;
  selectedMonth = ym;
  try {
    const res = await api("./api/history/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ month: ym }),
    });
    showToast(res.message || `${ym} 이용내역 조회를 시작했습니다.`);
    await loadData();
  } catch (e) { showToast(e.message); }
});

document.getElementById("btnFetchRecent6").addEventListener("click", async () => {
  try {
    const res = await api("./api/history/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ recent_months: 6 }),
    });
    showToast(res.message || "최근 6개월 이용내역 순차 수집을 시작했습니다.");
    await loadData();
  } catch (e) { showToast(e.message); }
});

async function runSearch() {
  const kw = document.getElementById("searchInput").value.trim();
  if (!kw) return showToast("검색어를 입력하세요.");
  const box = document.getElementById("searchResults");
  box.innerHTML = '<div class="card empty">충전소 검색 중...</div>';
  try {
    const res = await api("./api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keyword: kw }),
    });
    const items = res.items || [];
    if (!items.length) {
      box.innerHTML = '<div class="card empty">검색 결과가 없습니다.</div>';
      return;
    }
    box.innerHTML = items.map((it, idx) => `
      <div class="card" style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">
        <div>
          <div class="station-title">${esc(it.name)}</div>
          <div class="station-addr">${esc(it.address)}</div>
          <div style="font-size:0.78rem; margin-top:3px;">
            <span class="pill ${it.available_count > 0 ? "ok" : "err"}">${esc(it.message || `사용가능 ${it.available_count}/${it.total_count}대`)}</span>
            <span class="pill">${esc(it.speed || "-")} · ${esc(it.connector || "-")}</span>
          </div>
        </div>
        <button class="btn sm add-fav-btn" data-idx="${idx}">+ 단골 추가</button>
      </div>
    `).join("");
    box.querySelectorAll(".add-fav-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        const it = items[Number(btn.dataset.idx)];
        await api("./api/favorites", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sid: it.sid, name: it.name, address: it.address }),
        });
        showToast(`[${it.name}] 단골 충전소에 추가했습니다.`);
        await loadData();
      });
    });
  } catch (e) {
    box.innerHTML = `<div class="card empty">검색 오류: ${esc(e.message)}</div>`;
  }
}

document.getElementById("btnSearch").addEventListener("click", runSearch);
document.getElementById("searchInput").addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); runSearch(); }
});
document.getElementById("btnReloadLogs").addEventListener("click", loadLogs);

loadData();
</script>
</body>
</html>
"""


def create_web_app(service: KChargerAddonService) -> web.Application:
    app = web.Application()

    async def handle_index(request: web.Request) -> web.Response:
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def handle_data(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "version": ADDON_VERSION,
                "mqtt_connected": service.mqtt.is_connected if service.mqtt else False,
                "sync_in_progress": service.sync_in_progress,
                "sync_status_text": service.sync_status_text,
                "next_sync_kst": service.next_sync_kst,
                "last_error": service.last_error,
                "sync_interval_minutes": service.sync_interval_minutes,
                "request_delay_seconds": service.request_delay_seconds,
                "manual_cooldown_seconds": service.manual_cooldown_seconds,
                "cooldown_remaining": service.remaining_cooldown(),
                "summary": service.storage.get_summary(),
                "history": service.storage.get_monthly_stats(),
            }
        )

    async def handle_refresh(request: web.Request) -> web.Response:
        if service.sync_in_progress:
            return web.json_response({"error": "이미 조회가 진행 중입니다."}, status=409)
        rem = service.remaining_cooldown()
        if rem > 0:
            return web.json_response(
                {"error": f"서버 보호를 위해 {rem}초 후에 다시 시도하세요."},
                status=429,
            )
        asyncio.create_task(service.run_sync(manual=True))
        return web.json_response({"ok": True, "message": "단골 충전소·계정 상태 새로고침을 시작했습니다."})

    async def handle_history_sync(request: web.Request) -> web.Response:
        if service.sync_in_progress:
            return web.json_response({"error": "이미 조회가 진행 중입니다."}, status=409)
        body: dict[str, Any] = await request.json()
        months: list[tuple[int, int]] = []
        if body.get("month"):
            parts = str(body["month"]).split("-")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                months.append((int(parts[0]), int(parts[1])))
        elif body.get("recent_months"):
            n = max(1, min(12, int(body["recent_months"])))
            cur = now_kst()
            y, m = cur.year, cur.month
            for _ in range(n):
                months.append((y, m))
                m -= 1
                if m == 0:
                    m = 12
                    y -= 1
        if not months:
            return web.json_response({"error": "조회할 월을 지정하세요."}, status=400)
        asyncio.create_task(service.sync_history_months(months))
        return web.json_response({"ok": True, "message": f"이용내역 {len(months)}개월 조회를 시작했습니다."})

    async def handle_search(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        kw = str(body.get("keyword") or "").strip()
        if not kw:
            return web.json_response({"error": "검색어를 입력하세요."}, status=400)
        items = await service.search_stations(kw)
        return web.json_response({"ok": True, "items": items})

    async def handle_add_fav(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        sid = str(body.get("sid") or "").strip()
        if not sid:
            return web.json_response({"error": "충전소 SID가 필요합니다."}, status=400)
        added = service.storage.add_manual_favorite(
            sid,
            str(body.get("name") or ""),
            str(body.get("address") or ""),
        )
        if added and not service.sync_in_progress:
            asyncio.create_task(service.run_sync(manual=False))
        return web.json_response({"ok": True, "added": added})

    async def handle_del_fav(request: web.Request) -> web.Response:
        sid = request.match_info.get("sid", "")
        ok = service.storage.remove_manual_favorite(sid)
        if ok:
            service.publish_mqtt()
        return web.json_response({"ok": ok})

    async def handle_logs(request: web.Request) -> web.Response:
        return web.json_response({"logs": service.log_handler.get_logs()})

    app.router.add_get("/", handle_index)
    app.router.add_get("/api/data", handle_data)
    app.router.add_post("/api/refresh", handle_refresh)
    app.router.add_post("/api/history/sync", handle_history_sync)
    app.router.add_post("/api/search", handle_search)
    app.router.add_post("/api/favorites", handle_add_fav)
    app.router.add_delete("/api/favorites/{sid}", handle_del_fav)
    app.router.add_get("/api/logs", handle_logs)
    return app
