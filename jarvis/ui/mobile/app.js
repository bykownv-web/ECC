(function () {
  const $ = (id) => document.getElementById(id);
  let token = localStorage.getItem("jarvis_token") || "";
  const hash = new URLSearchParams((location.hash || "").replace(/^#/, ""));
  if (hash.get("t")) {
    token = hash.get("t");
    localStorage.setItem("jarvis_token", token);
    history.replaceState(null, "", location.pathname + location.search);
  }
  let speak = localStorage.getItem("jarvis_speak") !== "0";
  let ws;
  let since = 0;
  let recorder = null;
  let chunks = [];

  function authHeaders(extra) {
    return Object.assign({ Authorization: "Bearer " + token }, extra || {});
  }

  async function api(path, options) {
    const response = await fetch(path, Object.assign({ headers: authHeaders() }, options || {}));
    const kind = response.headers.get("content-type") || "";
    if (!response.ok) {
      let detail = response.statusText;
      if (kind.includes("json")) {
        const body = await response.json();
        detail = body.detail || detail;
      }
      throw new Error(detail || "Ошибка " + response.status);
    }
    if (kind.includes("audio")) return response.blob();
    if (kind.includes("json")) return response.json();
    return response.text();
  }

  function bubble(kind, text) {
    const node = document.createElement("div");
    node.className = "bubble " + kind;
    node.textContent = text;
    $("messages").appendChild(node);
    $("messages").scrollTop = $("messages").scrollHeight;
  }

  async function play(text) {
    if (!speak || !text) return;
    try {
      const blob = await api("/api/voice/tts", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ text: text }),
      });
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (err) {
      bubble("err", "Озвучка: " + err.message);
    }
  }

  async function ask(text) {
    text = (text || "").trim();
    if (!text) return;
    if (!token) {
      show("settings");
      bubble("err", "Сначала вставьте токен на вкладке «Настройки».");
      return;
    }
    bubble("user", text);
    $("chat-input").value = "";
    try {
      const data = await api("/api/chat", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ text: text }),
      });
      bubble("assistant", data.reply || "Готово.");
      play(data.reply || "");
    } catch (err) {
      bubble("err", err.message);
    }
  }

  function show(name) {
    document.querySelectorAll(".panel").forEach((node) => node.classList.toggle("active", node.id === "panel-" + name));
    document.querySelectorAll(".tab").forEach((node) => node.classList.toggle("active", node.dataset.tab === name));
    if (name === "settings") loadReminders();
    if (name === "tender") loadTender();
    if (name === "analyst") loadAnalyst();
  }

  function money(value) {
    if (value === null || value === undefined || value === "") return "—";
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return new Intl.NumberFormat("ru-RU").format(number) + " ₽";
  }

  function renderPurchases(items) {
    const root = $("proc-list");
    root.replaceChildren();
    (items || []).forEach((item) => {
      const card = document.createElement("article");
      card.className = "card";
      const title = document.createElement("b");
      title.textContent = item.title || item.number;
      const meta = document.createElement("span");
      meta.textContent = [item.law, item.customer, money(item.price), item.deadline ? "до " + item.deadline : ""].filter(Boolean).join(" · ");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "В заявку";
      button.addEventListener("click", () => startTender(item.number));
      card.append(title, meta, button);
      root.appendChild(card);
    });
  }

  async function search(event) {
    event.preventDefault();
    $("proc-status").textContent = "Ищу в ЕИС…";
    const tags = $("tags").value.split(",").map((part) => part.trim()).filter(Boolean);
    try {
      const data = await api("/api/procurements/search", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ tags: tags, fz44: $("fz44").checked, fz223: $("fz223").checked, only_active: true }),
      });
      renderPurchases(data.items);
      const notes = (data.notes || []).join(" ");
      $("proc-status").textContent = "Найдено: " + (data.items || []).length + (notes ? ". " + notes : "");
    } catch (err) {
      $("proc-status").textContent = err.message;
    }
  }

  async function startTender(number) {
    show("tender");
    $("tender-number").value = number || $("tender-number").value;
    $("tender-status").textContent = "Запускаю разбор…";
    try {
      const data = await api("/api/tender", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ number: $("tender-number").value.trim() }),
      });
      $("tender-status").textContent = data.text || "Запущено.";
      $("tender-body").textContent = JSON.stringify(data.state || {}, null, 2);
    } catch (err) {
      $("tender-status").textContent = err.message;
    }
  }

  async function loadTender() {
    if (!token) return;
    try {
      const data = await api("/api/tender");
      $("tender-body").textContent = JSON.stringify(data, null, 2);
    } catch (err) {
      $("tender-status").textContent = err.message;
    }
  }

  async function loadAnalyst() {
    if (!token) return;
    try {
      $("analyst-body").textContent = JSON.stringify(await api("/api/analyst"), null, 2);
    } catch (err) {
      $("analyst-status").textContent = err.message;
    }
  }

  async function loadReminders() {
    if (!token) return;
    try {
      const data = await api("/api/reminders");
      const list = $("reminders");
      list.replaceChildren();
      (data.items || []).forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item.due + " — " + item.text;
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "Снять";
        button.addEventListener("click", async () => {
          await api("/api/reminders/" + encodeURIComponent(item.id), { method: "DELETE" });
          loadReminders();
        });
        li.appendChild(button);
        list.appendChild(li);
      });
    } catch (err) {
      bubble("err", err.message);
    }
  }

  function connect() {
    if (!token || ws) return;
    const url = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/api/ws";
    ws = new WebSocket(url);
    ws.onopen = () => ws.send(JSON.stringify({ token: token }));
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.seq) since = data.seq;
      if (data.event === "procurement_results") renderPurchases((data.payload || {}).items);
      if (data.event === "tender_status" || data.event === "tender_state") {
        $("tender-status").textContent = (data.payload && data.payload.text) || (data.payload && data.payload.status) || "";
        if (data.payload && data.payload.state) $("tender-body").textContent = JSON.stringify(data.payload.state, null, 2);
      }
      if (data.event === "error" && data.payload && data.payload.text) bubble("err", data.payload.text);
    };
    ws.onclose = () => {
      ws = null;
      setTimeout(connect, 3000);
    };
  }

  async function toggleMic() {
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      bubble("err", "Этот браузер не записывает звук. Напишите текстом.");
      return;
    }
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    const mime = MediaRecorder.isTypeSupported("audio/mp4") ? "audio/mp4" : "";
    recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) chunks.push(event.data);
    };
    recorder.onstop = async () => {
      stream.getTracks().forEach((track) => track.stop());
      $("mic").setAttribute("aria-pressed", "false");
      const blob = new Blob(chunks, { type: recorder.mimeType || "audio/mp4" });
      const body = new FormData();
      const name = (blob.type || "").includes("webm") ? "speech.webm" : "speech.m4a";
      body.append("file", blob, name);
      try {
        const data = await api("/api/voice/stt", { method: "POST", body: body });
        if (!data.text) bubble("err", "Не разобрал запись.");
        else ask(data.text);
      } catch (err) {
        bubble("err", err.message);
      }
    };
    recorder.start();
    $("mic").setAttribute("aria-pressed", "true");
  }

  document.querySelectorAll(".tab").forEach((button) => {
    button.addEventListener("click", () => show(button.dataset.tab));
  });
  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    ask($("chat-input").value);
  });
  $("search-form").addEventListener("submit", search);
  $("tender-form").addEventListener("submit", (event) => {
    event.preventDefault();
    startTender($("tender-number").value.trim());
  });
  $("analyst-run").addEventListener("click", async () => {
    $("analyst-status").textContent = "Запускаю…";
    try {
      await api("/api/analyst/run", { method: "POST" });
      $("analyst-status").textContent = "Анализ идёт на компьютере. Обновите вкладку через минуту.";
    } catch (err) {
      $("analyst-status").textContent = err.message;
    }
  });
  $("mic").addEventListener("click", () => {
    toggleMic().catch((err) => bubble("err", err.message));
  });
  $("speak-toggle").setAttribute("aria-pressed", speak ? "true" : "false");
  $("speak-toggle").addEventListener("click", () => {
    speak = !speak;
    localStorage.setItem("jarvis_speak", speak ? "1" : "0");
    $("speak-toggle").setAttribute("aria-pressed", speak ? "true" : "false");
  });
  $("token").value = token;
  $("save-token").addEventListener("click", () => {
    token = $("token").value.trim();
    localStorage.setItem("jarvis_token", token);
    if (ws) ws.close();
    ws = null;
    connect();
    bubble("assistant", "Токен сохранён на этом iPhone.");
  });
  $("reminder-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("/api/reminders", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ text: $("reminder-text").value, minutes: Number($("reminder-minutes").value) }),
      });
      $("reminder-text").value = "";
      loadReminders();
    } catch (err) {
      bubble("err", err.message);
    }
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  api("/api/state").then((data) => {
    $("sub").textContent = data.ai || "iPhone";
  }).catch(() => {
    if (!token) show("settings");
  });
  connect();
})();
