"use strict";
const $ = (s) => document.querySelector(s);
function money(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " "); }
function showMsg(kind, text) { const m = $("#msg"); m.hidden = false; m.className = "result " + kind; m.textContent = text; }
function showLogin() { $("#login-view").hidden = false; $("#panel-view").hidden = true; }
function showPanel() { $("#login-view").hidden = true; $("#panel-view").hidden = false; }

async function api(path, opts = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  let data = null; try { data = await res.json(); } catch (e) {}
  return { status: res.status, data };
}

async function tryPanel() {
  const { status } = await api("/api/bookings");
  if (status === 401) { showLogin(); return; }
  showPanel(); await loadBookings(); await loadReminders();
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = $("#login-error"); err.textContent = "";
  const pwd = $("#password").value;
  if (!pwd) { err.textContent = "Введите пароль."; return; }
  const { status } = await api("/api/admin/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: pwd }) });
  if (status === 200) { $("#password").value = ""; showPanel(); await loadBookings(); await loadReminders(); }
  else err.textContent = "Неверный пароль.";
});
$("#password").addEventListener("input", () => { $("#login-error").textContent = ""; });
$("#logout").addEventListener("click", async () => { await api("/api/admin/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); showLogin(); });

$("#tab-bookings").addEventListener("click", () => selectTab("bookings"));
$("#tab-reminders").addEventListener("click", () => selectTab("reminders"));
function selectTab(which) {
  const b = which === "bookings";
  $("#tab-bookings").setAttribute("aria-selected", String(b));
  $("#tab-reminders").setAttribute("aria-selected", String(!b));
  $("#bookings-view").hidden = !b;
  $("#reminders-view").hidden = b;
}

async function loadBookings() {
  const { status, data } = await api("/api/bookings");
  if (status === 401) { showLogin(); return; }
  const rows = $("#bookings-rows"); rows.replaceChildren();
  const list = data.bookings || [];
  for (const b of list) {
    const tr = document.createElement("tr");
    [b.id, b.start_at, b.master_name, b.service_name, money(b.price) + " ₽", b.name, b.contact, b.channel === "sms" ? "SMS" : "ВК"].forEach((v) => {
      const td = document.createElement("td"); td.textContent = v; tr.append(td);
    });
    const td = document.createElement("td");
    const btn = document.createElement("button"); btn.type = "button"; btn.className = "ghost"; btn.textContent = "Отменить";
    btn.addEventListener("click", async () => {
      const r = await api("/api/bookings/" + b.id + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      if (r.status === 200) { showMsg("ok", "Запись отменена."); await loadBookings(); await loadReminders(); }
      else showMsg("err", (r.data && r.data.error) || "Не удалось отменить.");
    });
    td.append(btn); tr.append(td);
    rows.append(tr);
  }
  $("#bookings-info").textContent = "Всего записей: " + list.length;
  $("#bookings-empty").hidden = list.length > 0;
}

async function loadReminders() {
  const { status, data } = await api("/api/reminders");
  if (status === 401) { showLogin(); return; }
  const rows = $("#reminders-rows"); rows.replaceChildren();
  const list = data.reminders || [];
  const statusMap = { pending: "ожидает", sent: "отправлено", cancelled: "отменено", error: "ошибка" };
  for (const r of list) {
    const tr = document.createElement("tr");
    [r.id, r.booking_id, r.channel === "sms" ? "SMS" : "ВК", r.target, statusMap[r.status] || r.status, r.transport || "—", r.text].forEach((v) => {
      const td = document.createElement("td"); td.textContent = v; tr.append(td);
    });
    rows.append(tr);
  }
  $("#reminders-empty").hidden = list.length > 0;
}

$("#dispatch").addEventListener("click", async () => {
  const r = await api("/api/reminders/dispatch", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  if (r.status === 200 && r.data) showMsg("ok", "Обработано: " + r.data.processed + ", отправлено: " + r.data.sent + ".");
  else showMsg("err", (r.data && r.data.error) || "Не удалось отправить.");
  await loadReminders();
});

tryPanel().catch(() => showMsg("err", "Нет связи с сервисом. Проверьте, что сервер запущен."));
