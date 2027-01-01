"use strict";

const element = (id) => document.getElementById(id);
const formatDate = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeStyle: "short" });
const formatNumber = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

function label(tag, text, className) {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  return item;
}

function clock(seconds) {
  return formatDate.format(seconds * 1000);
}

function duration(seconds) {
  const minutes = Math.floor(seconds / 60);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor(minutes / 60) % 24;
  if (days) return `${days} д ${hours} ч`;
  if (hours) return `${hours} ч ${minutes % 60} мин`;
  return minutes ? `${minutes} мин` : "меньше минуты";
}

function size(bytes) {
  const exponent = Math.min(3, Math.floor(Math.log(Math.max(1, bytes)) / Math.log(1024)));
  return `${formatNumber.format(bytes / 1024 ** exponent)} ${["Б", "КиБ", "МиБ", "ГиБ"][exponent]}`;
}

function reading(id, value, progress) {
  element(id).textContent = value;
  const bar = element(`${id}-bar`);
  if (bar) {
    bar.hidden = progress === null;
    if (progress !== null) bar.value = progress;
  }
}

function showMetrics(metrics) {
  element("uptime").textContent = `Работает ${duration(metrics.uptime)}`;
  element("sample-time").textContent = `Последний замер ${clock(metrics.sampled)}`;
  reading("cpu", metrics.cpu === null ? "—" : `${formatNumber.format(metrics.cpu)}%`, metrics.cpu);

  const ram = metrics.memory_available;
  const total = metrics.memory_total;
  reading("memory", ram === null ? "—" : size(ram * 1024 ** 2),
    ram === null || !total ? null : 100 * ram / total);
  element("memory-caption").textContent = total ? `Свободно из ${size(total * 1024 ** 2)}` : "Свободная RAM";

  reading("disk", size(metrics.disk_free), 100 * metrics.disk_free / metrics.disk_total);
  element("disk-caption").textContent = `Свободно из ${size(metrics.disk_total)}`;

  const cpu = metrics.temperatures.find((sensor) => /^cpu/i.test(sensor.name));
  const mainSensor = cpu || metrics.temperatures[0];
  reading("temperature", mainSensor ? `${formatNumber.format(mainSensor.celsius)} °C` : "—", null);
  element("temperature-caption").textContent = mainSensor ? sensorName(mainSensor.name) : "Датчик недоступен";
  element("sensors").replaceChildren(...metrics.temperatures.filter((sensor) => sensor !== mainSensor)
    .map((sensor) => label("li", `${sensorName(sensor.name)} · ${formatNumber.format(sensor.celsius)} °C`)));
}

function sensorName(name) {
  return name.replace(/_thermal_zone$/, "").replace(/^(cpu|gpu|ddr|ve)$/i, (short) => short.toUpperCase());
}

function showNetwork(network, events) {
  const badge = element("network");
  if (network.online === null) {
    badge.textContent = "Проверяю интернет";
    delete badge.dataset.state;
  } else {
    badge.textContent = network.online ? "Интернет доступен" : "Нет ответа от интернета";
    badge.dataset.state = network.online ? "online" : "offline";
  }
  element("last-check").textContent = network.checked ? `Проверка ${clock(network.checked)}` : "";
  element("events-empty").hidden = events.length > 0;
  const names = { boot: "Загрузка приставки", online: "Интернет доступен", offline: "Нет ответа от интернета" };
  element("events").replaceChildren(...events.map((event, index) => {
    const row = label("li", "", "event");
    row.dataset.kind = event.kind;
    const body = label("div", "", "event-main");
    const previous = events[index + 1];
    let detail = clock(event.created);
    if (event.kind === "online" && previous?.kind === "offline" && previous.created <= event.created) {
      detail += ` · Сбой ${duration(event.created - previous.created)}`;
    }
    body.append(label("strong", names[event.kind] || "Событие"), label("span", detail, "subdued"));
    row.append(body);
    return row;
  }));
}

function showNotes(notes) {
  element("notes-empty").hidden = notes.length > 0;
  element("note-list").replaceChildren(...notes.map((note) => {
    const row = label("li", "", "entry");
    const content = label("div", "", "entry-main");
    content.append(label("strong", note.title));
    if (note.body) content.append(label("p", note.body, "subdued"));
    if (note.url) {
      const link = label("a", "Открыть ссылку");
      link.href = note.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      content.append(link);
    }
    content.append(label("p", clock(note.created), "subdued"));
    const remove = label("button", "Удалить", "button secondary entry-actions");
    remove.type = "button";
    remove.setAttribute("aria-label", `Удалить запись «${note.title}»`);
    remove.addEventListener("click", async () => {
      if (!window.confirm(`Удалить запись «${note.title}»?`)) return;
      await action(remove, element("note-feedback"), "/api/notes/delete", { id: note.id }, "Запись удалена.",
        () => element("note-title").focus());
    });
    row.append(content, remove);
    return row;
  }));
}

function showBackups(backups) {
  element("backups-empty").hidden = backups.length > 0;
  element("backup-list").replaceChildren(...backups.map((backup) => {
    const row = label("li", "", "entry");
    const content = label("div", "", "entry-main");
    content.append(label("strong", backup.name), label("p", `${clock(backup.created)} · ${size(backup.size)}`, "subdued"));
    const link = label("a", "Скачать", "entry-actions");
    link.href = `/backup/${encodeURIComponent(backup.name)}`;
    link.download = backup.name;
    link.setAttribute("aria-label", `Скачать ${backup.name}`);
    row.append(content, link);
    return row;
  }));
}

let refreshTask = null;
let configured = false;

async function request(path, payload) {
  const options = { cache: "no-store", credentials: "same-origin" };
  if (payload !== undefined) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Данные панели недоступны.");
  return data;
}

function refresh(forceLists = false) {
  if (refreshTask) return forceLists ? refreshTask.then(() => refresh(true)) : refreshTask;
  refreshTask = updatePanel(forceLists).finally(() => { refreshTask = null; });
  return refreshTask;
}

async function updatePanel(forceLists) {
  element("refresh").disabled = true;
  const error = element("load-error");
  try {
    const data = await request("/api/panel");
    showMetrics(data.metrics);
    showNetwork(data.network, data.events);
    const listHasFocus = element("note-list").contains(document.activeElement);
    if (forceLists || !listHasFocus) showNotes(data.notes);
    if (forceLists || !element("backup-list").contains(document.activeElement)) showBackups(data.backups);
    configured = data.wake_configured;
    element("wake-state").textContent = configured ? "Настроено" : "Не настроено";
    element("wake-details").textContent = configured
      ? "Отправить Wake-on-LAN в домашнюю сеть."
      : "Укажи MAC-адрес ноутбука командой wol в Termux.";
    element("wake-button").disabled = !configured || element("wake-button").dataset.busy === "1";
    error.hidden = true;
  } catch (problem) {
    error.textContent = problem instanceof TypeError ? "Сервер недоступен. Проверь подключение Tailscale." : problem.message;
    error.hidden = false;
  } finally {
    element("refresh").disabled = false;
  }
}

async function action(button, feedback, route, payload, success, onSuccess) {
  button.disabled = true;
  button.dataset.busy = "1";
  feedback.textContent = "";
  feedback.classList.remove("error");
  try {
    await request(route, payload);
    feedback.textContent = success;
    if (onSuccess) onSuccess();
    await refresh(true);
  } catch (problem) {
    feedback.textContent = problem instanceof TypeError ? "Связь потеряна. Попробуй ещё раз." : problem.message;
    feedback.classList.add("error");
  } finally {
    delete button.dataset.busy;
    button.disabled = button.id === "wake-button" && !configured;
  }
}

element("refresh").addEventListener("click", () => refresh(true));
element("note-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector("button");
  const fields = Object.fromEntries(new FormData(form));
  action(button, element("note-feedback"), "/api/notes", fields, "Запись сохранена.", () => {
    form.reset();
    element("note-title").focus();
  });
});
element("wake-button").addEventListener("click", (event) => {
  action(event.currentTarget, element("wake-feedback"), "/api/wake", {}, "Пакет пробуждения отправлен.");
});
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 30_000);
