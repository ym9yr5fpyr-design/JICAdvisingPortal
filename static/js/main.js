/* JIC Advising Portal - UI behaviour (vanilla JS, no dependencies) */
(function () {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const csrf = ($('meta[name="csrf-token"]') || {}).content;

  /* ---------- Mobile sidebar ---------- */
  $$("[data-menu-toggle]").forEach(b => b.addEventListener("click", e => {
    e.stopPropagation();
    document.body.classList.toggle("nav-open");
  }));
  document.addEventListener("click", e => {
    if (document.body.classList.contains("nav-open") && !e.target.closest(".sidebar")) document.body.classList.remove("nav-open");
  });

  /* ---------- Dropdowns (notifications, user menu) ---------- */
  $$("[data-dropdown]").forEach(dd => {
    const t = $("[data-dropdown-toggle]", dd);
    t && t.addEventListener("click", e => {
      e.stopPropagation();
      $$("[data-dropdown].open").forEach(o => o !== dd && o.classList.remove("open"));
      dd.classList.toggle("open");
    });
  });
  document.addEventListener("click", e => {
    if (!e.target.closest("[data-dropdown]")) $$("[data-dropdown].open").forEach(o => o.classList.remove("open"));
  });

  /* ---------- Auto-hide success flashes ---------- */
  $$(".alert[data-autohide].alert-success, .alert[data-autohide].alert-info").forEach(a =>
    setTimeout(() => { a.style.transition = "opacity .4s"; a.style.opacity = "0"; setTimeout(() => a.remove(), 400); }, 6000));

  /* ---------- Confirmation modal for critical actions ---------- */
  const modal = $("#confirmModal");
  let pendingForm = null, pendingBtn = null;
  function openConfirm(form, opts) {
    const o = opts || form.dataset;
    pendingForm = form;
    if (!opts) pendingBtn = null;
    $("#confirmTitle").textContent = o.confirm || "Are you sure?";
    $("#confirmText").textContent = o.confirmText || "Please confirm this action.";
    $("#confirmOk").textContent = o.confirmOk || "Confirm";
    const ok = $("#confirmOk"), ic = $("#confirmIcon");
    const positive = opts && !opts.danger;
    ok.className = "btn " + (positive ? "btn-success" : "btn-danger");
    ic.className = "m-icon" + (positive ? " ok" : (opts && opts.danger ? " danger" : ""));
    modal.classList.add("open");
    $("#confirmOk").focus();
  }
  function closeConfirm() { modal.classList.remove("open"); pendingForm = null; }
  if (modal) {
    $$("form[data-confirm]").forEach(f => f.addEventListener("submit", e => {
      if (f.dataset.confirmed) return;
      e.preventDefault();
      openConfirm(f);
    }));
    $("#confirmOk").addEventListener("click", () => {
      if (!pendingForm) return;
      const f = pendingForm, btn = pendingBtn;
      f.dataset.confirmed = "1";
      if (btn && btn.name) {            // keep the value of the clicked submit button (e.g. decision=Approved)
        const h = document.createElement("input");
        h.type = "hidden"; h.name = btn.name; h.value = btn.value; f.appendChild(h);
      }
      closeConfirm();
      f.submit();
    });
    // Submit buttons that need their own confirmation (Approve / Reject)
    $$("button[data-confirm-btn]").forEach(b => b.addEventListener("click", e => {
      e.preventDefault();
      pendingBtn = b;
      openConfirm(b.form, { confirm: b.dataset.confirmBtn, confirmText: b.dataset.confirmText, confirmOk: b.dataset.confirmOk,
                            danger: b.value === "Rejected" });
    }));
    $$("[data-close]", modal).forEach(b => b.addEventListener("click", closeConfirm));
    modal.addEventListener("click", e => { if (e.target === modal) closeConfirm(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape") closeConfirm(); });
  }

  /* ---------- Character counters ---------- */
  $$("textarea[data-count]").forEach(t => {
    const out = $(`[data-count-for="${t.id}"]`);
    if (out) t.addEventListener("input", () => (out.textContent = t.value.length));
  });

  /* ---------- Loading state on submit buttons (feedback) ---------- */
  $$("form").forEach(f => f.addEventListener("submit", e => {
    if (e.defaultPrevented) return;
    const btn = e.submitter;
    if (btn && btn.dataset.loading) {
      setTimeout(() => { btn.disabled = true; btn.textContent = btn.dataset.loading; }, 0);
    }
  }));

  /* ---------- Booking: validate topic & slot selection ---------- */
  const topicForm = $("form[data-validate-topic]");
  if (topicForm) topicForm.addEventListener("submit", e => {
    if (!$('input[name="reason"]:checked', topicForm)) {
      e.preventDefault();
      $("#topicError").classList.remove("hidden");
      $("#topicError").scrollIntoView({ behavior: "smooth", block: "center" });
    }
  });
  $$("form[data-validate-slot]").forEach(f => {
    f.addEventListener("submit", e => {
      if (!$('input[name="slot"]:checked', f)) {
        e.preventDefault();
        const err = $("#slotError");
        if (err) { err.classList.remove("hidden"); err.scrollIntoView({ behavior: "smooth", block: "center" }); }
      }
    });
    const summary = $("#summaryTime");
    $$('input[name="slot"]', f).forEach(r => r.addEventListener("change", () => {
      const err = $("#slotError"); if (err) err.classList.add("hidden");
      if (summary) { summary.textContent = r.nextElementSibling.textContent; summary.classList.remove("muted"); }
    }));
    const pre = $('input[name="slot"]:checked', f);
    if (pre && summary) { summary.textContent = pre.nextElementSibling.textContent; summary.classList.remove("muted"); }
  });

  /* ---------- Auto-submit selects (issue status) ---------- */
  $$("select[data-autosubmit]").forEach(s => s.addEventListener("change", () => s.form.submit()));

  /* ---------- Toggle sections ---------- */
  $$("[data-toggle-target]").forEach(cb => cb.addEventListener("change", () => {
    const t = $(cb.dataset.toggleTarget); if (t) t.classList.toggle("hidden", !cb.checked);
  }));
  $$("[data-role-switch]").forEach(r => r.addEventListener("change", () => {
    $$("[data-role-section]").forEach(s => s.classList.toggle("hidden", s.dataset.roleSection !== r.value));
  }));

  /* ---------- Warn about unsaved visit report ---------- */
  const unsaved = $("form[data-unsaved]");
  if (unsaved) {
    let dirty = false, submitting = false;
    unsaved.addEventListener("input", () => (dirty = true));
    unsaved.addEventListener("submit", () => (submitting = true));
    window.addEventListener("beforeunload", e => { if (dirty && !submitting) { e.preventDefault(); e.returnValue = ""; } });
  }

  /* ---------- Star rating label ---------- */
  const labels = { 1: "Poor", 2: "Fair", 3: "Good", 4: "Very good", 5: "Excellent" };
  $$('.star-input input').forEach(i => i.addEventListener("change", () => {
    const l = $("#ratingLabel"); if (l) { l.textContent = `${i.value} / 5 · ${labels[i.value]}`; l.classList.remove("muted"); l.style.fontWeight = 600; }
  }));

  /* ---------- Login helpers ---------- */
  $$("[data-demo]").forEach(b => b.addEventListener("click", () => {
    $("#email").value = b.dataset.demo; $("#password").value = b.dataset.pass; $("#password").focus();
  }));
  $$("[data-toggle-password]").forEach(b => b.addEventListener("click", () => {
    const p = b.parentElement.querySelector("input"); p.type = p.type === "password" ? "text" : "password";
  }));

  /* ---------- Sign up: password strength + match ---------- */
  const su = $("form[data-signup]");
  if (su) {
    const pw = $("#password"), pw2 = $("#confirm_password"), bar = $("#pwBar"), hint = $("#pwHint"), match = $("#pwMatch");
    const levels = [["Too short", 10, "var(--danger)"], ["Weak", 35, "var(--danger)"], ["Fair", 60, "#F2B451"], ["Good", 80, "var(--teal)"], ["Strong", 100, "var(--success)"]];
    pw.addEventListener("input", () => {
      const v = pw.value; let sc = 0;
      if (v.length >= 8) sc++; if (/[a-z]/i.test(v) && /\d/.test(v)) sc++; if (/[A-Z]/.test(v) && /[a-z]/.test(v)) sc++; if (/[^a-z0-9]/i.test(v) || v.length >= 12) sc++;
      const [label, w, c] = v.length < 8 ? levels[0] : levels[sc];
      bar.style.width = (v ? w : 0) + "%"; bar.style.background = c;
      if (hint) hint.textContent = !v ? "8–16 characters, letters and numbers." : (v.length > 16 ? "Too long: maximum 16 characters" : `Strength: ${label}`);
      if (v.length > 16) { bar.style.width = "100%"; bar.style.background = "var(--danger)"; }
    });
    const check = () => {
      if (!pw2.value) return match.classList.add("hidden");
      const ok = pw.value === pw2.value;
      match.classList.remove("hidden");
      match.style.color = ok ? "var(--success)" : "var(--danger)";
      match.textContent = ok ? "✓ Passwords match" : "Passwords do not match";
    };
    pw2.addEventListener("input", check); pw.addEventListener("input", check);
  }

  /* ---------- OTP boxes + countdown ---------- */
  const otp = $("form[data-otp]");
  if (otp) {
    const boxes = $$('.otp input', otp);
    boxes.forEach((b, i) => {
      b.addEventListener("input", () => { b.value = b.value.replace(/\D/g, "").slice(-1); if (b.value && boxes[i + 1]) boxes[i + 1].focus(); });
      b.addEventListener("keydown", e => { if (e.key === "Backspace" && !b.value && boxes[i - 1]) boxes[i - 1].focus(); });
      b.addEventListener("paste", e => {
        const d = (e.clipboardData.getData("text") || "").replace(/\D/g, "").slice(0, 6);
        if (d.length) { e.preventDefault(); d.split("").forEach((c, k) => { if (boxes[k]) boxes[k].value = c; }); (boxes[d.length] || boxes[5]).focus(); }
      });
    });
    const t = $("#otpTimer");
    if (t) {
      let sec = parseInt(t.dataset.seconds, 10) || 0;
      const tick = () => { t.textContent = sec > 0 ? `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}` : "expired"; if (sec <= 0) t.style.color = "var(--danger)"; sec--; };
      tick(); setInterval(() => sec >= -1 && tick(), 1000);
    }
  }
  $$(".toast[data-autohide]").forEach(tt => setTimeout(() => { tt.style.transition = "opacity .5s"; tt.style.opacity = "0"; setTimeout(() => tt.remove(), 500); }, 8000));

  /* ---------- File input label ---------- */
  const fileIn = $("#attachment");
  if (fileIn) fileIn.addEventListener("change", () => { const n = $("#fileName"); if (n) n.textContent = fileIn.files[0] ? fileIn.files[0].name : "Choose a file to upload"; });

  /* ---------- Chatbot ---------- */
  const chatForm = $("#chatForm");
  if (chatForm && window.CHAT) {
    const body = $("#chatBody"), input = $("#chatInput");
    const botIcon = '<span class="bot-avatar mini"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4M9 13.5v1M15 13.5v1M9.5 17.5h5"/><circle cx="12" cy="3.5" r="1"/></svg></span>';
    const esc = s => s.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const fmt = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    const scroll = () => (body.scrollTop = body.scrollHeight);
    const now = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    function add(role, html) {
      const el = document.createElement("div");
      el.className = "msg " + role;
      el.innerHTML = role === "bot" ? `${botIcon}<div><div class="bubble">${html}</div></div>` : `<div><div class="bubble">${html}</div><div class="time">${now()}</div></div>`;
      body.appendChild(el); scroll(); return el;
    }
    async function send(text) {
      text = text.trim(); if (!text) return;
      add("user", esc(text)); input.value = ""; input.disabled = true;
      const typing = add("bot", '<span class="typing"><i></i><i></i><i></i></span>');
      typing.querySelector(".bubble").style.padding = "0";
      try {
        const r = await fetch(window.CHAT.url, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify({ message: text }) });
        const data = await r.json();
        typing.remove();
        if (!r.ok) throw new Error(data.error || "Request failed");
        let html = fmt(data.reply);
        if (data.suggest_booking) html += `<div class="cta"><a class="btn btn-teal btn-sm" href="${data.book_url}">Book with my advisor →</a></div>`;
        add("bot", html);
      } catch (err) {
        typing.remove();
        add("bot", `<span style="color:var(--danger)">Sorry, I couldn't reply right now (${esc(err.message)}). Please try again.</span>`);
      } finally { input.disabled = false; input.focus(); }
    }
    chatForm.addEventListener("submit", e => { e.preventDefault(); send(input.value); });
    $$("#chatSuggest .chip").forEach(c => c.addEventListener("click", () => send(c.textContent)));
    scroll();
  }
})();
