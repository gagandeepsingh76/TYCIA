const state = {
  token: localStorage.getItem("tycia_token") || "",
  user: null,
  pillar: "All",
  readerSection: "journal", // journal | programs | about
  pane: "studio",
  articles: [],
  topics: [],
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3400);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  const resp = await fetch(path, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || `Request failed (${resp.status})`);
  return data;
}

function statusBadge(status) {
  const map = {
    DRAFT: ["b-slate", "Draft"],
    AI_REVISION_NEEDED: ["b-red", "Quality Fixes Needed"],
    IN_CONTENT_REVIEW: ["b-teal", "In Content Review"],
    CONTENT_REVISION_NEEDED: ["b-orange", "Content Edits Needed"],
    IN_VERIFIER_REVIEW: ["b-orange", "Awaiting Content Admin"],
    IN_ADMIN_REVIEW: ["b-orange", "Awaiting Content Admin"],
    VERIFIER_REVISION_NEEDED: ["b-red", "Content Admin Edits"],
    ADMIN_REVISION_NEEDED: ["b-red", "Content Admin Edits"],
    SCHEDULED: ["b-teal", "Scheduled"],
    PUBLISHED: ["b-green", "Published"],
  };
  const [cls, label] = map[status] || ["b-slate", status];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

// ==================== INIT & ROUTING (/ vs /portal) ====================
async function init() {
  if (state.token) {
    try {
      const me = await api("/api/auth/me");
      if (me.authenticated) state.user = me.user;
      else logout(false, false);
    } catch {
      logout(false, false);
    }
  }
  renderSidebarPermissions();

  const isPortal = window.location.pathname.startsWith("/portal");
  const params = new URLSearchParams(window.location.search);
  const slug = params.get("post");

  if (isPortal) {
    openPortalRoute(false);
  } else {
    enterPublicJournal(false);
    if (slug) await openPublicPost(slug);
  }

  window.addEventListener("popstate", () => {
    if (window.location.pathname.startsWith("/portal")) openPortalRoute(false);
    else enterPublicJournal(false);
  });
}

function renderSidebarPermissions() {
  const navStudio = document.getElementById("navStudio");
  const navContent = document.getElementById("navContent");
  const navAdmin = document.getElementById("navAdmin");
  const navLogs = document.getElementById("navLogs");
  const navTech = document.getElementById("navTech");
  const sbTechLabel = document.getElementById("sbTechLabel");

  [navStudio, navContent, navAdmin, navLogs, navTech, sbTechLabel].forEach((el) => el.classList.add("hidden"));
  if (!state.user) return;

  const role = state.user.role;
  const isStaff = ["AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"].includes(role);
  document.getElementById("sbUserLine").textContent = `${state.user.fullName} · ${state.user.email}`;
  document.getElementById("sbRoleBadge").textContent = role.replace("_", " ");

  if (isStaff) navStudio.classList.remove("hidden");
  if (["CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"].includes(role)) navContent.classList.remove("hidden");
  if (["CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"].includes(role)) navAdmin.classList.remove("hidden");
  if (role === "CHIEF_ADMIN") {
    sbTechLabel.classList.remove("hidden");
    navLogs.classList.remove("hidden");
    navTech.classList.remove("hidden");
  }
}

function openPortalRoute(pushUrl = true) {
  if (pushUrl && !window.location.pathname.startsWith("/portal")) {
    window.history.pushState({}, "", "/portal");
  }
  document.getElementById("publicShell").classList.add("hidden");

  const tabsEl = document.getElementById("portalAuthTabs");
  const readerCard = document.getElementById("readerAccountCard");

  if (!state.user) {
    document.getElementById("workspaceShell").classList.add("hidden");
    document.getElementById("portalAuthShell").classList.remove("hidden");
    tabsEl.classList.remove("hidden");
    readerCard.classList.add("hidden");
    switchAuthTab("loginPw");
    return;
  }

  if (state.user.role === "READER") {
    document.getElementById("workspaceShell").classList.add("hidden");
    document.getElementById("portalAuthShell").classList.remove("hidden");
    tabsEl.classList.add("hidden");
    ["paneLoginPw", "paneRegister", "paneForgot"].forEach((id) => document.getElementById(id).classList.add("hidden"));
    document.getElementById("authFeedback").innerHTML = "";
    readerCard.classList.remove("hidden");
    document.getElementById("readerAccountName").textContent = `${state.user.fullName} (${state.user.email})`;
    return;
  }

  document.getElementById("portalAuthShell").classList.add("hidden");
  document.getElementById("workspaceShell").classList.remove("hidden");
  if (state.user.role === "CONTENT_TEAM") switchWorkspacePane("content");
  else if (["CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"].includes(state.user.role)) switchWorkspacePane("admin");
  else switchWorkspacePane("studio");
}

function enterPublicJournal(pushUrl = true) {
  if (pushUrl && window.location.pathname.startsWith("/portal")) {
    window.history.pushState({}, "", "/");
  }
  document.getElementById("portalAuthShell").classList.add("hidden");
  document.getElementById("workspaceShell").classList.add("hidden");
  document.getElementById("publicShell").classList.remove("hidden");
  switchReaderSection("journal");
}

function switchReaderSection(section) {
  state.readerSection = section;
  ["readerJournalSec", "readerProgramsSec", "readerAboutSec"].forEach((id) =>
    document.getElementById(id).classList.add("hidden")
  );
  ["rNavJournal", "rNavPrograms", "rNavAbout"].forEach((id) =>
    document.getElementById(id).classList.remove("active")
  );
  document.getElementById("readerTopicStrip").classList.toggle("hidden", section !== "journal");

  if (section === "journal") {
    document.getElementById("readerJournalSec").classList.remove("hidden");
    document.getElementById("rNavJournal").classList.add("active");
    showPublicFeed();
  } else if (section === "programs") {
    document.getElementById("readerProgramsSec").classList.remove("hidden");
    document.getElementById("rNavPrograms").classList.add("active");
  } else {
    document.getElementById("readerAboutSec").classList.remove("hidden");
    document.getElementById("rNavAbout").classList.add("active");
  }
}

function browsePillarStories(pillar) {
  state.pillar = pillar;
  switchReaderSection("journal");
  document.querySelectorAll("#pillarFilterBar .cat-tab").forEach((b) => {
    b.classList.toggle("active", b.textContent.trim() === pillar);
  });
}

async function showPublicFeed() {
  document.getElementById("pubIntro").classList.remove("hidden");
  document.getElementById("publicPostReader").classList.add("hidden");
  document.getElementById("publicPostsFeed").classList.remove("hidden");
  await loadPublicPosts();
}

async function switchWorkspacePane(pane) {
  state.pane = pane;
  ["paneStudio", "paneContent", "paneAdmin", "paneLogs", "paneTech"].forEach((id) =>
    document.getElementById(id).classList.add("hidden")
  );
  document.querySelectorAll(".sb-link").forEach((b) =>
    b.classList.toggle("active", b.dataset.pane === pane)
  );

  if (pane === "studio") {
    document.getElementById("paneStudio").classList.remove("hidden");
    await loadStudioData();
  } else if (pane === "content") {
    document.getElementById("paneContent").classList.remove("hidden");
    await loadContentDesk();
  } else if (pane === "admin") {
    document.getElementById("paneAdmin").classList.remove("hidden");
    await loadAdminQueueAndVault();
  } else if (pane === "logs") {
    document.getElementById("paneLogs").classList.remove("hidden");
    await loadTeamAndEmailLogs();
  } else if (pane === "tech") {
    document.getElementById("paneTech").classList.remove("hidden");
    await loadTechAeoConsole();
  }
}

function logout(notify = true, redirect = true) {
  state.token = "";
  state.user = null;
  localStorage.removeItem("tycia_token");
  renderSidebarPermissions();
  if (redirect) openPortalRoute(false);
  if (notify) showToast("Signed out.");
}

// ==================== NORMAL READER JOURNAL ====================
function setPillarFilter(pillar, btn) {
  state.pillar = pillar;
  document.querySelectorAll("#pillarFilterBar .cat-tab").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  showPublicFeed();
}

function isValidImgUrl(url) {
  const u = (url || "").trim();
  return u.startsWith("https://") || u.startsWith("http://") || u.startsWith("/");
}

function isSafeHttpUrl(url) {
  const u = (url || "").trim().toLowerCase();
  return u.startsWith("https://") || u.startsWith("http://");
}

async function loadPublicPosts() {
  const q = document.getElementById("publicSearchInput").value.trim();
  const params = new URLSearchParams();
  if (state.pillar !== "All") params.set("pillar", state.pillar);
  if (q) params.set("q", q);
  const posts = await api(`/api/public/posts?${params.toString()}`);
  const feed = document.getElementById("publicPostsFeed");

  if (!posts.length) {
    feed.innerHTML = `<div class="panel" style="max-width:560px;"><p class="hint">No published stories in this category yet. Explore <a href="#" onclick="event.preventDefault(); switchReaderSection('programs');" style="color:var(--accent);">Our Programs</a> or check back soon.</p></div>`;
    return;
  }

  const [lead, ...rest] = posts;
  const leadHasImg = isValidImgUrl(lead.coverImageUrl);
  const leadHtml = `
    <article class="lead-story ${leadHasImg ? "" : "lead-story-noimg"}" onclick="openPublicPost('${esc(lead.slug)}')">
      ${leadHasImg ? `<img class="lead-story-img" src="${esc(lead.coverImageUrl)}" alt="${esc(lead.coverImageAlt || lead.title)}" onerror="this.style.display='none'" />` : ""}
      <div>
        <div class="story-pillar">${esc(lead.pillar)}</div>
        <h2>${esc(lead.title)}</h2>
        <p class="story-excerpt">${esc(lead.directAnswer || lead.subtitle || "")}</p>
        <div class="story-byline">By <strong>${esc(lead.author?.fullName || "TYCIA Team")}</strong> · ${esc(lead.readingTimeMin)} min read</div>
      </div>
    </article>
  `;

  const gridHtml = rest.length
    ? `<div class="stories-grid">${rest
        .map(
          (p) => `<article class="story-item" onclick="openPublicPost('${esc(p.slug)}')">
            ${isValidImgUrl(p.coverImageUrl) ? `<img class="story-item-img" src="${esc(p.coverImageUrl)}" alt="${esc(p.coverImageAlt || p.title)}" onerror="this.style.display='none'" />` : ""}
            <div class="story-pillar">${esc(p.pillar)}</div>
            <h3>${esc(p.title)}</h3>
            <p class="story-excerpt">${esc((p.directAnswer || p.subtitle || "").slice(0, 155))}${(p.directAnswer || "").length > 155 ? "..." : ""}</p>
            <div class="story-byline">By <strong>${esc(p.author?.fullName || "TYCIA Team")}</strong> · ${esc(p.readingTimeMin)} min read</div>
          </article>`
        )
        .join("")}</div>`
    : "";

  feed.innerHTML = leadHtml + gridHtml;
}

function renderMarkdownLite(md) {
  const lines = (md || "").split(/\r?\n/);
  let html = "";
  let inList = false;
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      if (inList) { html += "</ul>"; inList = false; }
      continue;
    }
    if (line.startsWith("## ")) {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<h2>${esc(line.slice(3))}</h2>`;
    } else if (line.startsWith("### ")) {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<h3>${esc(line.slice(4))}</h3>`;
    } else if (line.startsWith("- ") || line.startsWith("* ")) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${esc(line.slice(2)).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")}</li>`;
    } else {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<p>${esc(line).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")}</p>`;
    }
  }
  if (inList) html += "</ul>";
  return html;
}

async function openPublicPost(slug) {
  try {
    const post = await api(`/api/public/posts/${encodeURIComponent(slug)}`);
    document.getElementById("pubIntro").classList.add("hidden");
    document.getElementById("publicPostsFeed").classList.add("hidden");
    const reader = document.getElementById("publicPostReader");
    reader.classList.remove("hidden");
    window.scrollTo({ top: 0, behavior: "smooth" });

    const impactHtml = (post.impactTable || []).length
      ? `<div class="reader-section">
           <h3>Program Snapshot</h3>
           <table class="clean-table">
             <thead><tr><th>Program</th><th>Focus</th><th>Details</th></tr></thead>
             <tbody>${post.impactTable.map((r) => `<tr><td><strong>${esc(r.program)}</strong></td><td>${esc(r.metric)}</td><td>${esc(r.value)}</td></tr>`).join("")}</tbody>
           </table>
         </div>`
      : "";

    const faqsHtml = (post.faqs || []).length
      ? `<div class="reader-section">
           <h3>Frequently Asked Questions</h3>
           ${post.faqs.map((f) => `<div class="faq-row"><strong>${esc(f.question)}</strong><p>${esc(f.answer)}</p></div>`).join("")}
         </div>`
      : "";

    const safeSources = (post.sources || []).filter((s) => isSafeHttpUrl(s.url));
    const sourcesHtml = safeSources.length
      ? `<div class="reader-section">
           <h3>Sources &amp; Further Reading</h3>
           <p class="hint">${safeSources.map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer" style="color:var(--accent); margin-right:14px;">${esc(s.label)} ↗</a>`).join("")}</p>
         </div>`
      : "";

    reader.innerHTML = `
      <article class="reader-wrap">
        <button class="reader-back" onclick="showPublicFeed()">← Back to All Stories</button>
        <div class="story-pillar">${esc(post.pillar)}</div>
        <h1 class="reader-title">${esc(post.title)}</h1>
        ${post.subtitle ? `<p class="reader-sub">${esc(post.subtitle)}</p>` : ""}
        <div class="reader-meta">
          By <strong>${esc(post.author?.fullName || "TYCIA Staff")}</strong> · ${esc(post.readingTimeMin)} min read
        </div>
        ${isValidImgUrl(post.coverImageUrl) ? `<img class="reader-cover" src="${esc(post.coverImageUrl)}" alt="${esc(post.coverImageAlt || post.title)}" onerror="this.style.display='none'" />` : ""}
        ${post.coverImageAlt && isValidImgUrl(post.coverImageUrl) ? `<div class="reader-caption">${esc(post.coverImageAlt)}</div>` : ""}
        ${post.directAnswer ? `<div class="reader-summary"><div class="reader-summary-label">Overview</div><div>${esc(post.directAnswer)}</div></div>` : ""}
        <div class="reader-prose">${renderMarkdownLite(post.bodyMarkdown)}</div>
        ${impactHtml}
        ${faqsHtml}
        ${sourcesHtml}
      </article>
    `;
  } catch (e) {
    showToast(e.message || "Could not open story.");
  }
}

// ==================== STAFF PORTAL AUTH & EMAIL OTP ====================
function switchAuthTab(tab) {
  const tabs = { loginPw: "tabLoginPw", register: "tabRegister" };
  const panes = { loginPw: "paneLoginPw", register: "paneRegister", forgot: "paneForgot" };
  Object.values(tabs).forEach((id) => document.getElementById(id).classList.remove("active"));
  Object.values(panes).forEach((id) => document.getElementById(id).classList.add("hidden"));
  if (tabs[tab]) document.getElementById(tabs[tab]).classList.add("active");
  document.getElementById(panes[tab]).classList.remove("hidden");
  document.getElementById("authFeedback").innerHTML = "";
}
function setAuthMsg(html) {
  document.getElementById("authFeedback").innerHTML = html;
}

function completeAuthSession(data) {
  state.token = data.accessToken;
  state.user = data.user;
  localStorage.setItem("tycia_token", state.token);
  renderSidebarPermissions();
  showToast(`Signed in as ${data.user.fullName}`);
  openPortalRoute(true);
}

async function submitPasswordLogin() {
  const email = document.getElementById("loginEmail").value.trim();
  const password = document.getElementById("loginPassword").value;
  if (!email || !password) return setAuthMsg(`<div class="banner-err">Enter both email and password.</div>`);
  try {
    const data = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
    completeAuthSession(data);
  } catch (e) { setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`); }
}

function startOtpCooldown(btnId, originalLabel, seconds = 30) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  let left = seconds;
  btn.disabled = true;
  btn.textContent = `Resend OTP in ${left}s`;
  const timer = setInterval(() => {
    left -= 1;
    if (left <= 0) { clearInterval(timer); btn.disabled = false; btn.textContent = originalLabel; }
    else btn.textContent = `Resend OTP in ${left}s`;
  }, 1000);
}

function switchToRegisterWithEmail(email) {
  switchAuthTab("register");
  document.getElementById("regEmail").value = email || "";
  document.getElementById("regName").focus();
}

async function requestLoginOtp() {
  const email = document.getElementById("otpLoginEmail").value.trim();
  if (!email) return setAuthMsg(`<div class="banner-err">Enter your registered email.</div>`);
  const btn = document.getElementById("btnReqLoginOtp");
  btn.disabled = true;
  btn.textContent = "Sending OTP...";
  try {
    const res = await api("/api/auth/login/request-otp", { method: "POST", body: JSON.stringify({ email }) });
    document.getElementById("otpLoginVerifyBox").classList.remove("hidden");
    document.getElementById("otpLoginCode").focus();
    startOtpCooldown("btnReqLoginOtp", "Resend 6-Digit Login OTP", res.cooldownSeconds || 30);
    setAuthMsg(res.sandboxOtp
      ? `<div class="banner-warn">${esc(res.message)} <strong>Sandbox OTP: ${esc(res.sandboxOtp)}</strong></div>`
      : `<div class="banner-ok">${esc(res.message)}</div>`);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "Send 6-Digit Login OTP";
    if (e.message.toLowerCase().includes("no account found")) {
      setAuthMsg(`<div class="banner-err">${esc(e.message)} <button type="button" class="btn btn-sm" style="margin-left:6px;" onclick="switchToRegisterWithEmail('${esc(email)}')">Register This Email →</button></div>`);
    } else setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`);
  }
}

async function verifyLoginOtp() {
  const email = document.getElementById("otpLoginEmail").value.trim();
  const otp = document.getElementById("otpLoginCode").value.trim();
  if (!/^\d{6}$/.test(otp)) return setAuthMsg(`<div class="banner-err">Enter the 6-digit numeric OTP.</div>`);
  try {
    const data = await api("/api/auth/login/verify-otp", { method: "POST", body: JSON.stringify({ email, otp }) });
    completeAuthSession(data);
  } catch (e) { setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`); }
}

async function requestRegisterOtp() {
  const full_name = document.getElementById("regName").value.trim();
  const email = document.getElementById("regEmail").value.trim();
  const password = document.getElementById("regPassword").value;
  if (full_name.length < 2) return setAuthMsg(`<div class="banner-err">Enter your full name.</div>`);
  if (!email.includes("@")) return setAuthMsg(`<div class="banner-err">Enter a valid email address.</div>`);
  if (password.length < 8) return setAuthMsg(`<div class="banner-err">Password must be at least 8 characters.</div>`);
  const btn = document.getElementById("btnReqRegOtp");
  btn.disabled = true;
  btn.textContent = "Sending Verification OTP...";
  try {
    const res = await api("/api/auth/register/request-otp", {
      method: "POST",
      body: JSON.stringify({ email, full_name, password }),
    });
    document.getElementById("regVerifyBox").classList.remove("hidden");
    document.getElementById("regOtpCode").focus();
    startOtpCooldown("btnReqRegOtp", "Resend Verification OTP", res.cooldownSeconds || 30);
    setAuthMsg(res.sandboxOtp
      ? `<div class="banner-warn">${esc(res.message)} <strong>Sandbox OTP: ${esc(res.sandboxOtp)}</strong></div>`
      : `<div class="banner-ok">${esc(res.message)}</div>`);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "Send Verification OTP";
    setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`);
  }
}

async function verifyRegisterOtp() {
  const email = document.getElementById("regEmail").value.trim();
  const otp = document.getElementById("regOtpCode").value.trim();
  const password = document.getElementById("regPassword").value;
  if (!/^\d{6}$/.test(otp)) return setAuthMsg(`<div class="banner-err">Enter the 6-digit verification OTP.</div>`);
  try {
    const data = await api("/api/auth/register/verify-otp", { method: "POST", body: JSON.stringify({ email, otp, password }) });
    completeAuthSession(data);
  } catch (e) { setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`); }
}

async function requestForgotOtp() {
  const email = document.getElementById("forgotEmail").value.trim();
  if (!email) return setAuthMsg(`<div class="banner-err">Enter your account email.</div>`);
  const btn = document.getElementById("btnReqForgotOtp");
  btn.disabled = true;
  btn.textContent = "Sending Reset OTP...";
  try {
    const res = await api("/api/auth/forgot-password/request-otp", { method: "POST", body: JSON.stringify({ email }) });
    document.getElementById("forgotResetBox").classList.remove("hidden");
    document.getElementById("forgotOtpCode").focus();
    startOtpCooldown("btnReqForgotOtp", "Resend Reset OTP", res.cooldownSeconds || 30);
    setAuthMsg(res.sandboxOtp
      ? `<div class="banner-warn">${esc(res.message)} <strong>Sandbox OTP: ${esc(res.sandboxOtp)}</strong></div>`
      : `<div class="banner-ok">${esc(res.message)}</div>`);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "Send Reset OTP";
    setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`);
  }
}

async function submitForgotReset() {
  const email = document.getElementById("forgotEmail").value.trim();
  const otp = document.getElementById("forgotOtpCode").value.trim();
  const new_password = document.getElementById("forgotNewPw").value;
  if (!/^\d{6}$/.test(otp) || new_password.length < 8) return setAuthMsg(`<div class="banner-err">Provide a valid 6-digit OTP and password (8+ chars).</div>`);
  try {
    const data = await api("/api/auth/forgot-password/reset", { method: "POST", body: JSON.stringify({ email, otp, new_password }) });
    completeAuthSession(data);
  } catch (e) { setAuthMsg(`<div class="banner-err">${esc(e.message)}</div>`); }
}

// ==================== AUTHOR STUDIO ====================
function updateDaWordCount() {
  const txt = document.getElementById("artDirectAnswer").value.trim();
  const words = txt ? txt.split(/\s+/).length : 0;
  const badge = document.getElementById("daWordBadge");
  badge.textContent = `${words} words`;
  badge.className = "badge " + (words >= 40 && words <= 65 ? "b-green" : words > 0 ? "b-orange" : "b-slate");
}

function insertTemplateSnippet(kind) {
  const box = document.getElementById("artBody");
  box.value += kind === "heading"
    ? `\n\n## How Does This Program Help Communities?\n\n`
    : `\n\n- **Key Milestone:** Describe outcome here.\n- **Community Impact:** Describe outcome here.\n`;
}

function resolveComposerImgUrl(url) {
  const clean = (url || "").trim();
  if (!clean) return "";
  const m = clean.match(/(?:drive\.google\.com\/(?:file\/d\/|open\?id=|uc\?(?:[^#]*&)?id=|thumbnail\?id=)|lh3\.googleusercontent\.com\/d\/)([A-Za-z0-9_-]{10,})/);
  if (m) return `/api/media/drive/${m[1]}`;
  return clean;
}

function previewComposerCover() {
  const img = document.getElementById("artCoverPreview");
  const resolved = resolveComposerImgUrl(document.getElementById("artCoverUrl").value);
  if (isValidImgUrl(resolved)) {
    img.src = resolved;
    img.classList.remove("hidden");
  } else {
    img.classList.add("hidden");
  }
}

async function uploadCoverFile(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  const statusEl = document.getElementById("artCoverUploadStatus");
  statusEl.textContent = "Uploading...";
  const form = new FormData();
  form.append("file", file);
  try {
    const resp = await fetch("/api/media/upload", {
      method: "POST",
      headers: state.token ? { Authorization: `Bearer ${state.token}` } : {},
      body: form,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "Upload failed");
    document.getElementById("artCoverUrl").value = data.url;
    statusEl.textContent = "Uploaded!";
    previewComposerCover();
    showToast("Cover image uploaded.");
  } catch (e) {
    statusEl.textContent = e.message;
  } finally {
    input.value = "";
  }
}

function resetComposer() {
  document.getElementById("artId").value = "";
  document.getElementById("artTopicId").value = "";
  document.getElementById("composerHeading").textContent = "Story Composer";
  ["artTitle", "artSubtitle", "artDirectAnswer", "artBody", "artCoverUrl", "artCoverAlt", "artTags", "artSources", "artFaqs"].forEach(
    (id) => (document.getElementById(id).value = "")
  );
  document.getElementById("artConsent").checked = false;
  document.getElementById("artCoverUploadStatus").textContent = "";
  previewComposerCover();
  document.getElementById("composerFeedback").innerHTML = "";
  document.getElementById("aiScorecardPanel").innerHTML = `<p class="hint">Save a draft and click <strong>Run Quality Check</strong> to view suggestions.</p>`;
  document.getElementById("articleCommentsHistory").innerHTML = "";
  updateDaWordCount();
}

function parseLinesPipe(text, mode) {
  return (text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean).map((l) => {
    const [a, b] = l.split("|").map((x) => (x || "").trim());
    if (mode === "sources") return a && b ? { label: a, url: b } : null;
    return a && b ? { question: a, answer: b } : null;
  }).filter(Boolean);
}

function buildArticlePayload() {
  return {
    topic_id: document.getElementById("artTopicId").value ? Number(document.getElementById("artTopicId").value) : null,
    title: document.getElementById("artTitle").value.trim(),
    subtitle: document.getElementById("artSubtitle").value.trim(),
    pillar: document.getElementById("artPillar").value,
    direct_answer: document.getElementById("artDirectAnswer").value.trim(),
    body_markdown: document.getElementById("artBody").value.trim(),
    cover_image_url: document.getElementById("artCoverUrl").value.trim(),
    cover_image_alt: document.getElementById("artCoverAlt").value.trim(),
    tags: document.getElementById("artTags").value.split(",").map((x) => x.trim()).filter(Boolean),
    sources: parseLinesPipe(document.getElementById("artSources").value, "sources"),
    faqs: parseLinesPipe(document.getElementById("artFaqs").value, "faqs"),
    impact_table: [],
    beneficiary_consent_confirmed: document.getElementById("artConsent").checked,
  };
}

async function loadStudioData() {
  const [topics, articles] = await Promise.all([api("/api/topics"), api("/api/articles")]);
  state.topics = topics;
  state.articles = articles;

  document.getElementById("studioTopicsList").innerHTML = topics.length
    ? topics.map((t) => `
        <div style="padding:8px 0; border-bottom:1px solid var(--rule); display:flex; justify-content:space-between; gap:8px; align-items:center;">
          <div>
            <div style="font-weight:600; font-size:13px;">${esc(t.title)}</div>
            <div class="hint">${esc(t.pillar)} · Due ${esc(t.dueDate || "Flexible")} · ${esc(t.status)}</div>
          </div>
          <button class="btn btn-sm" onclick="startFromTopic(${t.id})">Draft</button>
        </div>`).join("")
    : `<p class="hint">No topics assigned yet.</p>`;

  document.getElementById("studioArticlesList").innerHTML = articles.length
    ? articles.map((a) => `
        <div style="padding:8px 0; border-bottom:1px solid var(--rule); display:flex; justify-content:space-between; gap:8px; align-items:center;">
          <div>
            <div style="font-weight:600; font-size:13px;">${esc(a.title)}</div>
            <div style="display:flex; gap:6px; align-items:center; margin-top:3px;">
              ${statusBadge(a.status)}
              <span class="hint">Internal check: ${esc(a.latestAiScore)}/100</span>
            </div>
          </div>
          <button class="btn btn-sm" onclick="loadArticleIntoComposer(${a.id})">Open</button>
        </div>`).join("")
    : `<p class="hint">No drafts created yet.</p>`;
}

function startFromTopic(topicId) {
  const t = state.topics.find((x) => x.id === topicId);
  if (!t) return;
  resetComposer();
  document.getElementById("artTopicId").value = t.id;
  document.getElementById("artTitle").value = t.title;
  document.getElementById("artPillar").value = t.pillar;
  document.getElementById("artTags").value = t.targetKeywords || "";
  document.getElementById("composerHeading").textContent = `Drafting Assigned Topic #${t.id}`;
  showToast("Topic loaded.");
}

async function loadArticleIntoComposer(articleId) {
  const art = await api(`/api/articles/${articleId}`);
  document.getElementById("artId").value = art.id;
  document.getElementById("artTopicId").value = art.topicId || "";
  document.getElementById("composerHeading").textContent = `Story #${art.id} (${art.status})`;
  document.getElementById("artTitle").value = art.title;
  document.getElementById("artSubtitle").value = art.subtitle || "";
  document.getElementById("artPillar").value = art.pillar;
  document.getElementById("artDirectAnswer").value = art.directAnswer || "";
  document.getElementById("artBody").value = art.bodyMarkdown || "";
  document.getElementById("artCoverUrl").value = art.coverImageUrl || "";
  document.getElementById("artCoverAlt").value = art.coverImageAlt || "";
  previewComposerCover();
  document.getElementById("artTags").value = (art.tags || []).join(", ");
  document.getElementById("artSources").value = (art.sources || []).map((s) => `${s.label} | ${s.url}`).join("\n");
  document.getElementById("artFaqs").value = (art.faqs || []).map((f) => `${f.question} | ${f.answer}`).join("\n");
  document.getElementById("artConsent").checked = Boolean(art.beneficiaryConsentConfirmed);
  updateDaWordCount();
  if (art.aiReport) renderAiScorecard(art.aiReport);
  document.getElementById("articleCommentsHistory").innerHTML = (art.comments || []).length
    ? `<div class="panel-title" style="font-size:13px; margin-bottom:6px;">Editorial Feedback</div>` +
      art.comments.map((c) => `<div class="check-item"><div class="check-item-head"><span>${esc(c.reviewerName)} (${esc(c.stage)})</span><span>${esc(c.decision)}</span></div><div class="hint">${esc(c.comment)}</div></div>`).join("")
    : "";
}

async function saveArticleDraft() {
  const fb = document.getElementById("composerFeedback");
  fb.innerHTML = "";
  const payload = buildArticlePayload();
  if (payload.title.length < 10) { fb.innerHTML = `<div class="banner-err">Headline must be at least 10 characters.</div>`; return null; }
  const existingId = document.getElementById("artId").value;
  try {
    const saved = existingId
      ? await api(`/api/articles/${existingId}`, { method: "PUT", body: JSON.stringify(payload) })
      : await api("/api/articles", { method: "POST", body: JSON.stringify(payload) });
    document.getElementById("artId").value = saved.id;
    document.getElementById("composerHeading").textContent = `Story #${saved.id} (${saved.status})`;
    fb.innerHTML = `<div class="banner-ok">Draft saved (#${saved.id}).</div>`;
    await loadStudioData();
    return saved;
  } catch (e) { fb.innerHTML = `<div class="banner-err">${esc(e.message)}</div>`; return null; }
}

function renderAiScorecard(r) {
  const blocks = [
    ["Formatting & Structure", r.formatting],
    ["Language & Style", r.language],
    ["Fact-Check & TYCIA Vault", r.factCheck],
    ["Beneficiary Privacy Guardrail", r.privacy],
    ["Search Readiness (Internal)", r.aeo],
  ];
  document.getElementById("aiScorecardPanel").innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
      <strong style="font-size:18px;">${esc(r.overallScore)} / 100</strong>
      <span class="badge ${r.passed ? "b-green" : "b-red"}">${r.passed ? "Cleared" : "Fixes Needed"}</span>
    </div>
    <p class="hint" style="margin-bottom:10px;">${esc(r.summary)}</p>
    ${blocks.map(([label, d]) => {
      const items = [
        ...(d?.blockers || []).map((x) => `<li style="color:var(--red); font-weight:600;">Blocker: ${esc(x)}</li>`),
        ...(d?.issues || []).map((x) => `<li style="color:var(--amber);">Fix: ${esc(x)}</li>`),
        ...(d?.verifiedClaims || []).map((x) => `<li style="color:var(--teal);">✓ ${esc(x)}</li>`),
        ...(d?.passedChecks || []).map((x) => `<li style="color:var(--green);">✓ ${esc(x)}</li>`),
      ].join("");
      return `<div class="check-item"><div class="check-item-head"><span>${esc(label)}</span><span>${esc(d?.score ?? 0)}/${esc(d?.maxScore ?? 20)}</span></div><ul>${items}</ul></div>`;
    }).join("")}
  `;
}

async function runAiGate(submitToContent) {
  const saved = await saveArticleDraft();
  if (!saved) return;
  const fb = document.getElementById("composerFeedback");
  try {
    const res = await api(`/api/articles/${saved.id}/ai-check`, {
      method: "POST",
      body: JSON.stringify({ submit_to_content: submitToContent }),
    });
    renderAiScorecard(res.aiResult);
    await loadStudioData();
    const mailCount = (res.notifications || []).length;
    if (submitToContent && res.aiResult.passed) {
      fb.innerHTML = `<div class="banner-ok">Cleared quality check (${res.aiResult.overallScore}/100) and submitted to Content Team (${mailCount} notification email(s) sent).</div>`;
    } else if (submitToContent) {
      fb.innerHTML = `<div class="banner-err">Quality check flagged ${res.aiResult.blockersCount} blocker(s). Resolve the highlighted items before submitting.</div>`;
    } else {
      fb.innerHTML = `<div class="banner-ok">Internal quality check completed (${res.aiResult.overallScore}/100).</div>`;
    }
  } catch (e) { fb.innerHTML = `<div class="banner-err">${esc(e.message)}</div>`; }
}

// ==================== CONTENT TEAM DESK ====================
function toggleAssignTopicBox() {
  document.getElementById("assignTopicPanel").classList.toggle("hidden");
}

async function loadContentDesk() {
  const [authors, articles] = await Promise.all([api("/api/authors"), api("/api/articles")]);
  document.getElementById("topicAssignee").innerHTML = authors.map((a) => `<option value="${a.id}">${esc(a.fullName)} (${esc(a.role)})</option>`).join("");
  const pending = articles.filter((a) => a.status === "IN_CONTENT_REVIEW");
  document.getElementById("contentQueueList").innerHTML = pending.length
    ? `<table class="clean-table"><thead><tr><th>Story</th><th>Author</th><th>Quality Check</th><th></th></tr></thead><tbody>` +
      pending.map((a) => `<tr>
        <td><strong>${esc(a.title)}</strong><div class="hint">${esc(a.pillar)}</div></td>
        <td>${esc(a.author?.fullName || "Author")}</td>
        <td><span class="badge b-teal">${esc(a.latestAiScore)}/100</span></td>
        <td><button class="btn btn-sm btn-primary" onclick="openContentReview(${a.id})">Review</button></td>
      </tr>`).join("") + `</tbody></table>`
    : `<p class="hint">No stories currently awaiting Content Team review.</p>`;
}

async function createTopic() {
  const fb = document.getElementById("topicFeedback");
  fb.innerHTML = "";
  const title = document.getElementById("topicTitle").value.trim();
  if (title.length < 8) return (fb.innerHTML = `<div class="banner-err">Topic title must be at least 8 characters.</div>`);
  try {
    const res = await api("/api/topics", {
      method: "POST",
      body: JSON.stringify({
        title,
        pillar: document.getElementById("topicPillar").value,
        assigned_to_id: Number(document.getElementById("topicAssignee").value),
        due_date: document.getElementById("topicDueDate").value,
        target_keywords: document.getElementById("topicKeywords").value,
        brief: document.getElementById("topicBrief").value,
      }),
    });
    fb.innerHTML = `<div class="banner-ok">Topic assigned (#${res.id}). Email alert status: ${esc(res.emailNotification?.status || "LOGGED")}.</div>`;
    document.getElementById("topicTitle").value = "";
    document.getElementById("topicBrief").value = "";
  } catch (e) { fb.innerHTML = `<div class="banner-err">${esc(e.message)}</div>`; }
}

async function openContentReview(articleId) {
  const art = await api(`/api/articles/${articleId}`);
  const box = document.getElementById("contentReviewWorkspace");
  box.classList.remove("hidden");
  box.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
      <div class="panel-title" style="margin:0;">Reviewing: ${esc(art.title)}</div>
      <span class="badge b-teal">Internal Check ${esc(art.latestAiScore)}/100</span>
    </div>
    <div class="reader-summary" style="margin:10px 0 14px;"><div class="reader-summary-label">Story Overview</div><div>${esc(art.directAnswer)}</div></div>
    <div class="reader-prose" style="font-size:15px; max-height:280px; overflow-y:auto; border:1px solid var(--rule); padding:14px; border-radius:6px;">${renderMarkdownLite(art.bodyMarkdown)}</div>
    <div class="form-group" style="margin-top:12px;">
      <label>Editorial Comment (required when requesting revisions)</label>
      <textarea id="contentReviewNote" rows="2" class="form-control" placeholder="Notes for Author or Chief Admin..."></textarea>
    </div>
    <div style="display:flex; gap:8px;">
      <button class="btn btn-teal" onclick="submitContentDecision(${art.id}, 'APPROVE')">Approve &amp; Email Chief Admin</button>
      <button class="btn btn-danger" onclick="submitContentDecision(${art.id}, 'REQUEST_REVISIONS')">Request Revisions (Email Author)</button>
    </div>
  `;
}

async function submitContentDecision(articleId, decision) {
  const comment = document.getElementById("contentReviewNote").value.trim();
  try {
    const res = await api(`/api/articles/${articleId}/content-review`, { method: "POST", body: JSON.stringify({ decision, comment }) });
    showToast(`Saved (${decision}). ${(res.notifications || []).length} email alert(s) triggered.`);
    document.getElementById("contentReviewWorkspace").classList.add("hidden");
    await loadContentDesk();
  } catch (e) { alert(e.message); }
}

// ==================== CONTENT ADMIN / CHIEF ADMIN PUBLISHING, PUBLISHED LIST & VAULT ====================
function formatPublishedDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

async function loadAdminQueueAndVault() {
  const [articles, vault] = await Promise.all([api("/api/articles"), api("/api/vault")]);
  const queue = articles.filter((a) => ["IN_VERIFIER_REVIEW", "IN_ADMIN_REVIEW", "SCHEDULED"].includes(a.status));
  const published = articles.filter((a) => a.status === "PUBLISHED");

  document.getElementById("adminQueueList").innerHTML = queue.length
    ? `<table class="clean-table"><thead><tr><th>Story</th><th>Reviewed By</th><th>Check</th><th></th></tr></thead><tbody>` +
      queue.map((a) => `<tr>
        <td><strong>${esc(a.title)}</strong><div class="hint">${statusBadge(a.status)} · ${esc(a.pillar)}</div></td>
        <td>${esc(a.contentReviewer || "Content Team")}</td>
        <td>${esc(a.latestAiScore)}/100</td>
        <td><button class="btn btn-sm btn-accent" onclick="openAdminDecision(${a.id})">Review &amp; Publish</button></td>
      </tr>`).join("") + `</tbody></table>`
    : `<p class="hint">No stories currently awaiting Content Admin approval.</p>`;

  document.getElementById("publishedBlogsManager").innerHTML = published.length
    ? `<table class="clean-table"><thead><tr><th>Published Blog</th><th>Domain</th><th>Author</th><th>Published Date</th><th>Actions</th></tr></thead><tbody>` +
      published.map((a) => `<tr>
        <td><strong>${esc(a.title)}</strong></td>
        <td><span class="badge b-slate">${esc(a.pillar)}</span></td>
        <td>${esc(a.author?.fullName || "Author")}</td>
        <td>${esc(formatPublishedDate(a.publishedAt || a.updatedAt))}</td>
        <td style="display:flex; gap:6px;">
          <a class="btn btn-sm" href="/?post=${esc(a.slug)}" target="_blank">View ↗</a>
          <button class="btn btn-sm btn-danger" onclick="deletePublishedBlog(${a.id}, '${esc(a.title)}')">Delete</button>
        </td>
      </tr>`).join("") + `</tbody></table>`
    : `<p class="hint">No published blogs on the site yet.</p>`;

  document.getElementById("vaultList").innerHTML = `<table class="clean-table"><thead><tr><th>Program</th><th>Key</th><th>Verified Fact</th><th></th></tr></thead><tbody>` +
    vault.map((f) => `<tr>
      <td><strong>${esc(f.programName)}</strong></td>
      <td><code>${esc(f.factKey)}</code></td>
      <td>${esc(f.verifiedValue)}</td>
      <td><button class="btn btn-sm btn-danger" onclick="deleteVaultFact(${f.id})">Delete</button></td>
    </tr>`).join("") + `</tbody></table>`;
}

async function deletePublishedBlog(articleId, title) {
  if (!confirm(`Delete "${title}" from the published platform? This action cannot be undone.`)) return;
  try {
    await api(`/api/articles/${articleId}`, { method: "DELETE" });
    document.getElementById("adminReviewWorkspace").classList.add("hidden");
    showToast(`Deleted "${title}".`);
    await loadAdminQueueAndVault();
  } catch (e) {
    alert(e.message);
  }
}

async function openAdminDecision(articleId) {
  const art = await api(`/api/articles/${articleId}`);
  const box = document.getElementById("adminReviewWorkspace");
  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="panel-title">Content Admin Sign-Off: ${esc(art.title)}</div>
    <p class="hint" style="margin-bottom:10px;">Author: ${esc(art.author?.fullName || "")} · Content Reviewer: ${esc(art.contentReviewer || "")} · Quality Score: ${esc(art.latestAiScore)}/100</p>
    <div class="reader-summary" style="margin:10px 0 14px;"><div class="reader-summary-label">Story Overview</div><div>${esc(art.directAnswer)}</div></div>
    <div class="reader-prose" style="font-size:15px; max-height:240px; overflow-y:auto; border:1px solid var(--rule); padding:14px; border-radius:6px;">${renderMarkdownLite(art.bodyMarkdown)}</div>
    <div class="grid-2" style="margin-top:12px;">
      <div class="form-group">
        <label>Content Admin Note (required if requesting revisions)</label>
        <input id="adminNote" class="form-control" placeholder="Optional sign-off note or mandatory revision instructions" />
      </div>
      <div class="form-group">
        <label>Schedule Date (if scheduling)</label>
        <input id="adminScheduleDate" type="datetime-local" class="form-control" />
      </div>
    </div>
    <div style="display:flex; gap:8px; flex-wrap:wrap;">
      <button class="btn btn-accent" onclick="submitAdminDecision(${art.id}, 'PUBLISH')">Approve &amp; Publish Live</button>
      <button class="btn btn-teal" onclick="submitAdminDecision(${art.id}, 'SCHEDULE')">Schedule</button>
      <button class="btn btn-danger" onclick="submitAdminDecision(${art.id}, 'REQUEST_REVISIONS')">Request Revisions</button>
    </div>
  `;
}

async function submitAdminDecision(articleId, decision) {
  const comment = document.getElementById("adminNote").value.trim();
  const scheduled_for = document.getElementById("adminScheduleDate").value;
  try {
    const res = await api(`/api/articles/${articleId}/verifier-decision`, { method: "POST", body: JSON.stringify({ decision, comment, scheduled_for }) });
    showToast(`Decision saved (${decision}). ${(res.notifications || []).length} notification(s) dispatched.`);
    document.getElementById("adminReviewWorkspace").classList.add("hidden");
    await loadAdminQueueAndVault();
  } catch (e) { alert(e.message); }
}

async function addVaultFact() {
  const program_name = document.getElementById("vaultProgram").value.trim();
  const fact_key = document.getElementById("vaultKey").value.trim() || "program_scope";
  const verified_value = document.getElementById("vaultValue").value.trim();
  if (!program_name || !verified_value) return alert("Program name and verified fact are required.");
  await api("/api/vault", { method: "POST", body: JSON.stringify({ program_name, pillar: "Education", fact_key, verified_value }) });
  document.getElementById("vaultProgram").value = "";
  document.getElementById("vaultKey").value = "";
  document.getElementById("vaultValue").value = "";
  showToast("Knowledge Vault updated.");
  await loadAdminQueueAndVault();
}

async function deleteVaultFact(id) {
  await api(`/api/vault/${id}`, { method: "DELETE" });
  await loadAdminQueueAndVault();
}

async function loadTeamAndEmailLogs() {
  const [users, emails] = await Promise.all([api("/api/admin/users"), api("/api/logs/emails")]);
  document.getElementById("adminUsersTable").innerHTML = `
    <table class="clean-table">
      <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Update</th></tr></thead>
      <tbody>${users.map((u) => `<tr>
        <td><strong>${esc(u.fullName)}</strong></td>
        <td>${esc(u.email)}</td>
        <td><span class="badge b-slate">${esc(u.role)}</span></td>
        <td><select class="form-control" style="padding:4px 6px; font-size:12px;" onchange="changeUserRole(${u.id}, this.value)">
          ${["READER", "AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CHIEF_ADMIN"].map((r) => `<option value="${r}" ${(u.role === "CONTENT_VERIFIER" ? "CONTENT_ADMIN" : u.role) === r ? "selected" : ""}>${r}</option>`).join("")}
        </select></td>
      </tr>`).join("")}</tbody>
    </table>
  `;

  document.getElementById("emailLogsTable").innerHTML = `
    <table class="clean-table">
      <thead><tr><th>Event &amp; Subject</th><th>Recipient</th><th>Status</th></tr></thead>
      <tbody>${emails.slice(0, 20).map((e) => `<tr>
        <td><strong>${esc(e.eventType)}</strong><div class="hint">${esc(e.subject)}</div></td>
        <td>${esc(e.recipientEmail)}<div class="hint">${esc(e.recipientRole)}</div></td>
        <td><span class="badge ${e.deliveryStatus === "SENT" ? "b-green" : "b-orange"}">${esc(e.deliveryStatus)}</span></td>
      </tr>`).join("")}</tbody>
    </table>
  `;
}

async function createStaffInternally() {
  const fb = document.getElementById("addStaffFeedback");
  fb.innerHTML = "";
  const full_name = document.getElementById("staffName").value.trim();
  const email = document.getElementById("staffEmail").value.trim();
  const department = document.getElementById("staffDept").value.trim() || "Editorial";
  const role = document.getElementById("staffRole").value;
  const password = document.getElementById("staffPassword").value;
  if (full_name.length < 2 || !email.includes("@") || password.length < 8) {
    return (fb.innerHTML = `<div class="banner-err">Provide full name, valid email, and password (8+ chars).</div>`);
  }
  try {
    const res = await api("/api/admin/users", {
      method: "POST",
      body: JSON.stringify({ full_name, email, department, role, password }),
    });
    fb.innerHTML = `<div class="banner-ok">Added ${esc(res.user.fullName)} as ${esc(res.user.role)} (Email notice: ${esc(res.emailNotification?.status || "LOGGED")}).</div>`;
    ["staffName", "staffEmail", "staffDept", "staffPassword"].forEach((id) => (document.getElementById(id).value = ""));
    await loadTeamAndEmailLogs();
  } catch (e) {
    fb.innerHTML = `<div class="banner-err">${esc(e.message)}</div>`;
  }
}

async function changeUserRole(userId, role) {
  try {
    await api(`/api/admin/users/${userId}/role`, { method: "PATCH", body: JSON.stringify({ role }) });
    showToast("Role updated.");
  } catch (e) {
    alert(e.message);
  }
  await loadTeamAndEmailLogs();
}

async function sendAdminTestEmail() {
  const to_email = document.getElementById("adminTestEmailTo").value.trim();
  if (!to_email || !to_email.includes("@")) return alert("Enter a valid email address.");
  try {
    await api("/api/admin/test-email", { method: "POST", body: JSON.stringify({ to_email }) });
    showToast(`Test email sent to ${to_email}.`);
    document.getElementById("adminTestEmailTo").value = "";
    await loadTeamAndEmailLogs();
  } catch (e) { alert(e.message); }
}

async function loadTechAeoConsole() {
  const [tech, posts, audits] = await Promise.all([
    api("/api/admin/tech-overview"),
    api("/api/public/posts"),
    api("/api/logs/audit"),
  ]);

  const warningsHtml = (tech.securityWarnings || []).length
    ? `<div class="banner-err" style="grid-column:1 / -1; margin-top:4px;"><strong>Pre-Deployment Readiness:</strong> ${tech.securityWarnings.map((w) => esc(w)).join(" · ")}</div>`
    : `<div class="banner-ok" style="grid-column:1 / -1; margin-top:4px;"><strong>Security Check:</strong> Custom JWT secret &amp; CORS restrictions configured.</div>`;

  document.getElementById("techMetricsGrid").innerHTML = `
    <div class="panel" style="margin-bottom:0;">
      <div class="hint">AI Scoring &amp; Quality Gate</div>
      <div style="font-size:20px; font-weight:800; margin-top:4px;">Avg ${esc(tech.averageAiScore)} / 100</div>
      <div class="hint">${esc(tech.passedAiChecks)} passed out of ${esc(tech.totalAiChecks)} checks · AI API: ${tech.aiEnhancementConfigured ? "Active" : "Built-in Engine"}</div>
    </div>
    <div class="panel" style="margin-bottom:0;">
      <div class="hint">Email Notifications &amp; OTP</div>
      <div style="font-size:20px; font-weight:800; margin-top:4px;">${esc(tech.sentEmailNotifications)} Sent</div>
      <div class="hint">${esc(tech.totalEmailNotifications)} total logged (${esc(tech.failedEmailNotifications)} failed) · Service: ${tech.emailConfigured ? "Connected" : "Sandbox"}</div>
    </div>
    <div class="panel" style="margin-bottom:0;">
      <div class="hint">Database &amp; Publishing</div>
      <div style="font-size:20px; font-weight:800; margin-top:4px;">${esc(tech.publishedCount)} Live Stories</div>
      <div class="hint">Engine: ${esc(tech.databaseEngine)} · ${esc(tech.auditEventsCount)} audit events</div>
    </div>
    ${warningsHtml}
  `;

  const box = document.getElementById("techPublishedTable");
  document.getElementById("techJsonLdBox").classList.add("hidden");
  if (!posts.length) {
    box.innerHTML = `<p class="hint">No published articles yet. Publish an article to inspect its JSON-LD and crawler links.</p>`;
  } else {
    box.innerHTML = `
      <table class="clean-table">
        <thead><tr><th>Article Title</th><th>Internal AI Score</th><th>Crawler URL</th><th>Schema</th></tr></thead>
        <tbody>${posts.map((p) => `<tr>
          <td><strong>${esc(p.title)}</strong><div class="hint">${esc(p.pillar)}</div></td>
          <td><span class="badge b-teal">${esc(p.latestAiScore)}/100</span></td>
          <td><a href="/post/${esc(p.slug)}" target="_blank" style="color:var(--teal);">/post/${esc(p.slug)} ↗</a></td>
          <td><button class="btn btn-sm" onclick="inspectTechJsonLd('${esc(p.slug)}')">Inspect JSON-LD</button></td>
        </tr>`).join("")}</tbody>
      </table>
    `;
  }

  document.getElementById("techAuditTable").innerHTML = audits.length
    ? `<table class="clean-table"><thead><tr><th>Action</th><th>Actor</th><th>Transition</th><th>Details</th></tr></thead><tbody>` +
      audits.slice(0, 15).map((a) => `<tr>
        <td><strong>${esc(a.action)}</strong></td>
        <td>${esc(a.actorEmail)} <span class="hint">(${esc(a.actorRole)})</span></td>
        <td><span class="hint">${esc(a.fromStatus || "—")} → ${esc(a.toStatus || "—")}</span></td>
        <td class="hint">${esc(a.details)}</td>
      </tr>`).join("") + `</tbody></table>`
    : `<p class="hint">No audit events recorded yet.</p>`;
}

async function inspectTechJsonLd(slug) {
  const post = await api(`/api/public/posts/${encodeURIComponent(slug)}`);
  document.getElementById("techJsonLdBox").classList.remove("hidden");
  document.getElementById("techJsonLdTitle").textContent = `Schema.org JSON-LD: ${post.title}`;
  document.getElementById("techSsrLink").href = `/post/${post.slug}`;
  document.getElementById("techJsonLdPre").textContent = JSON.stringify(post.jsonLd, null, 2);
}

init();
