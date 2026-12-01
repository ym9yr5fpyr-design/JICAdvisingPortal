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

  /* ---------- Chatbot Assistance: click a question -> show its answer only ---------- */
  const qButtons = $$(".q-btn[data-question]");
  if (qButtons.length && window.CHAT) {
    const body = $("#answerBody");
    const esc = s => s.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const fmt = s => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    qButtons.forEach(btn => btn.addEventListener("click", async () => {
      qButtons.forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      body.innerHTML = '<div class="answer-q">' + esc(btn.innerText.trim()) + '</div><span class="typing"><i></i><i></i><i></i></span>';
      try {
        const r = await fetch(window.CHAT.url, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
                                                 body: JSON.stringify({ question_id: btn.dataset.question }) });
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Request failed");
        let html = '<div class="answer-q">' + esc(data.question) + '</div><div class="answer-a">' + fmt(data.reply) + '</div>';
        if (data.suggest_booking) html += '<a class="btn btn-teal btn-sm mt-4" href="' + data.book_url + '">Book with my advisor →</a>';
        body.innerHTML = html;
      } catch (err) {
        body.innerHTML = '<div class="alert alert-error">Sorry, the answer could not be loaded (' + esc(err.message) + '). Please try again.</div>';
      }
      if (window.innerWidth < 1180) $("#answerCard").scrollIntoView({ behavior: "smooth" });
    }));
  }
})();
