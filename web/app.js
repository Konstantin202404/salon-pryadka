"use strict";
const $ = (s) => document.querySelector(s);
let services = [];
let masters = [];

function money(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " "); }
function priceLabel(s) { return money(s.price) + " ₽ · " + s.minutes + " мин"; }
function selectedService() {
  const c = document.querySelector('input[name="service"]:checked');
  return c ? services.find((s) => s.id === c.value) : null;
}
function channel() {
  const c = document.querySelector('input[name="channel"]:checked');
  return c ? c.value : "sms";
}

async function loadMeta() {
  const res = await fetch("/api/services", { credentials: "same-origin" });
  const data = await res.json();
  services = data.services; masters = data.masters;
  const box = $("#service-list"); box.replaceChildren();
  for (const s of services) {
    const label = document.createElement("label"); label.className = "option";
    const r = document.createElement("input"); r.type = "radio"; r.name = "service"; r.value = s.id;
    const span = document.createElement("span");
    const strong = document.createElement("strong"); strong.textContent = s.name;
    const meta = document.createElement("span"); meta.className = "option-meta"; meta.textContent = " · " + priceLabel(s);
    span.append(strong, meta); label.append(r, span); box.append(label);
  }
  box.addEventListener("change", () => {
    const s = selectedService();
    $("#current-price").textContent = s ? "Цена: " + priceLabel(s) : "Услуга не выбрана";
    document.getElementById("service-error").textContent = "";
  });
  const msel = $("#master"); msel.replaceChildren();
  for (const m of masters) {
    const o = document.createElement("option"); o.value = m.id; o.textContent = m.name; msel.append(o);
  }
  msel.addEventListener("change", () => loadSlots());
  await loadSlots();
  const first = box.querySelector('input[name="service"]');
  if (first) first.focus();
}

async function loadSlots() {
  const master = $("#master").value;
  const res = await fetch("/api/slots?master=" + encodeURIComponent(master), { credentials: "same-origin" });
  const data = await res.json();
  const sel = $("#slot"); sel.replaceChildren();
  for (const s of data.slots) {
    const o = document.createElement("option");
    o.value = String(s.id);
    o.textContent = s.start_at + (s.left > 0 ? "" : " — занято");
    o.disabled = s.left === 0;
    sel.append(o);
  }
  const firstFree = data.slots.find((s) => s.left > 0);
  if (firstFree) sel.value = String(firstFree.id);
}

$("#book-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  ["service-error", "slot-error", "name-error", "contact-error"].forEach((id) => (document.getElementById(id).textContent = ""));
  ["name", "contact"].forEach((id) => document.getElementById(id).setAttribute("aria-invalid", "false"));
  const result = $("#result"); result.hidden = true; result.className = "result";

  const s = selectedService();
  const slotId = $("#slot").value ? Number($("#slot").value) : null;
  const name = $("#name").value.trim();
  const contact = $("#contact").value.trim();
  let bad = false;
  if (!s) { document.getElementById("service-error").textContent = "Выберите услугу."; bad = true; }
  if (!slotId) { document.getElementById("slot-error").textContent = "Выберите время."; bad = true; }
  if (name.length < 2 || name.length > 60) { document.getElementById("name-error").textContent = "Имя: от 2 до 60 символов."; $("#name").setAttribute("aria-invalid", "true"); bad = true; }
  if (contact.length < 3 || contact.length > 120) { document.getElementById("contact-error").textContent = "Контакт: от 3 до 120 символов."; $("#contact").setAttribute("aria-invalid", "true"); bad = true; }
  if (bad) return;

  const btn = $("#submit"); btn.disabled = true;
  try {
    const res = await fetch("/api/bookings", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slot_id: slotId, service_id: s.id, name: name, contact: contact, channel: channel() }),
    });
    const data = await res.json();
    if (res.status === 201) {
      result.hidden = false; result.classList.add("ok");
      result.textContent = "Вы записаны: " + data.slot.master_name + ", " + data.slot.start_at + " — " + s.name + ". Напомним " + (channel() === "sms" ? "по SMS" : "в ВК") + ": " + contact + ".";
      $("#name").value = ""; $("#contact").value = "";
      await loadSlots();
    } else if (res.status === 409) {
      document.getElementById("slot-error").textContent = data.error || "Это время занято.";
      await loadSlots();
    } else {
      const f = data.field;
      if (f === "name") { document.getElementById("name-error").textContent = data.error; $("#name").setAttribute("aria-invalid", "true"); }
      else if (f === "contact") { document.getElementById("contact-error").textContent = data.error; $("#contact").setAttribute("aria-invalid", "true"); }
      else if (f === "slot_id") document.getElementById("slot-error").textContent = data.error;
      else document.getElementById("service-error").textContent = data.error || "Проверьте данные.";
    }
  } catch (err) {
    result.hidden = false; result.classList.add("err");
    result.textContent = "Нет связи с сервисом. Проверьте, что сервер запущен.";
  } finally { btn.disabled = false; }
});
["name", "contact"].forEach((id) => document.getElementById(id).addEventListener("input", () => {
  document.getElementById(id + "-error").textContent = "";
  document.getElementById(id).setAttribute("aria-invalid", "false");
}));

loadMeta().catch(() => {
  const r = $("#result"); r.hidden = false; r.classList.add("err");
  r.textContent = "Нет связи с сервисом. Проверьте, что сервер запущен.";
});
