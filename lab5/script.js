/*
 * Лабораторная №5 — клиентская логика чата «Интеллектуальный помощник».
 *
 * Страница отправляет вопрос на Flask-сервер (POST /api/chat), получает
 * ответ модели и отображает его. История чата и настройки модели хранятся
 * в localStorage браузера и передаются на сервер при каждом запросе.
 */
(() => {
  "use strict";

  const STORAGE_KEYS = {
    history: "lab5_chat_history_v1",
    settings: "lab5_chat_settings_v1",
  };
  // Максимум сообщений истории, которые храним и отправляем на сервер.
  const MAX_HISTORY = 8;
  const MAX_HISTORY_FOR_REQUEST = 8;

  const els = {
    chat: document.getElementById("chat"),
    welcome: document.getElementById("welcome"),
    form: document.getElementById("chatForm"),
    input: document.getElementById("messageInput"),
    sendBtn: document.getElementById("sendBtn"),
    clearBtn: document.getElementById("clearBtn"),
    errorBox: document.getElementById("errorBox"),
    temperature: document.getElementById("temperature"),
    temperatureValue: document.getElementById("temperatureValue"),
    maxLength: document.getElementById("maxLength"),
    maxLengthValue: document.getElementById("maxLengthValue"),
    statusBadge: document.getElementById("statusBadge"),
    statusText: document.getElementById("statusText"),
  };

  let history = loadJSON(STORAGE_KEYS.history, []);
  if (!Array.isArray(history)) history = [];
  history = history.filter(
    (m) => m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string"
  );

  const settings = Object.assign(
    { temperature: 0.7, maxLength: 800 },
    loadJSON(STORAGE_KEYS.settings, {})
  );

  let isBusy = false;

  // ------------------------------------------------------------------
  // Хранилище localStorage (с защитой от недоступности/битых данных)
  // ------------------------------------------------------------------
  function loadJSON(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (_err) {
      return fallback;
    }
  }

  function saveJSON(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch (_err) {
      // localStorage может быть отключён (приватный режим) — работаем без него.
    }
  }

  function saveHistory() {
    // Храним только последние MAX_HISTORY сообщений, чтобы не раздувать хранилище.
    history = history.slice(-MAX_HISTORY);
    saveJSON(STORAGE_KEYS.history, history);
  }

  function saveSettings() {
    saveJSON(STORAGE_KEYS.settings, settings);
  }

  // ------------------------------------------------------------------
  // Отрисовка
  // ------------------------------------------------------------------
  function hideWelcome() {
    if (els.welcome) els.welcome.hidden = true;
  }

  function scrollToBottom() {
    els.chat.scrollTop = els.chat.scrollHeight;
  }

  function createMessageElement(role, content, options = {}) {
    const wrapper = document.createElement("div");
    wrapper.className = `message message-${role}${options.error ? " message-error" : ""}`;

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = role === "user" ? "Вы" : "AI";

    const body = document.createElement("div");
    body.className = "message-body";

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    // textContent безопасен: HTML из ответа модели не интерпретируется.
    if (options.loading) {
      bubble.innerHTML =
        '<span class="typing" aria-label="Модель печатает"><span></span><span></span><span></span></span>';
    } else {
      bubble.textContent = content;
    }
    body.appendChild(bubble);

    if (options.meta) {
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = options.meta;
      body.appendChild(meta);
    }

    wrapper.appendChild(avatar);
    wrapper.appendChild(body);
    return wrapper;
  }

  function appendMessage(role, content, options = {}) {
    hideWelcome();
    const node = createMessageElement(role, content, options);
    els.chat.appendChild(node);
    scrollToBottom();
    return node;
  }

  function renderHistory() {
    // Очищаем ленту, оставляя приветственный блок.
    Array.from(els.chat.querySelectorAll(".message")).forEach((n) => n.remove());
    if (!history.length) {
      if (els.welcome) els.welcome.hidden = false;
      return;
    }
    hideWelcome();
    history.forEach((m) => appendMessage(m.role, m.content));
    scrollToBottom();
  }

  function showError(text) {
    els.errorBox.textContent = text;
    els.errorBox.hidden = false;
  }

  function clearError() {
    els.errorBox.textContent = "";
    els.errorBox.hidden = true;
  }

  function setBusy(busy) {
    isBusy = busy;
    els.sendBtn.disabled = busy;
    els.sendBtn.classList.toggle("loading", busy);
    els.sendBtn.querySelector(".btn-label").textContent = busy ? "Ждём…" : "Отправить";
    els.input.disabled = busy;
    if (!busy) els.input.focus();
  }

  function autoResizeInput() {
    els.input.style.height = "auto";
    els.input.style.height = `${Math.min(els.input.scrollHeight, 160)}px`;
  }

  // ------------------------------------------------------------------
  // Настройки модели
  // ------------------------------------------------------------------
  function applySettingsToUI() {
    const t = Number(settings.temperature);
    const l = Number(settings.maxLength);
    els.temperature.value = Number.isFinite(t) ? t : 0.7;
    els.maxLength.value = Number.isFinite(l) ? l : 800;
    els.temperatureValue.textContent = Number(els.temperature.value).toFixed(1);
    els.maxLengthValue.textContent = String(els.maxLength.value);
  }

  els.temperature.addEventListener("input", () => {
    settings.temperature = Number(els.temperature.value);
    els.temperatureValue.textContent = settings.temperature.toFixed(1);
    saveSettings();
  });

  els.maxLength.addEventListener("input", () => {
    settings.maxLength = Number(els.maxLength.value);
    els.maxLengthValue.textContent = String(settings.maxLength);
    saveSettings();
  });

  // ------------------------------------------------------------------
  // Проверка состояния сервера
  // ------------------------------------------------------------------
  async function checkHealth() {
    els.statusBadge.className = "status status-checking";
    els.statusText.textContent = "Проверка…";
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      const data = await response.json();
      if (response.ok && data.status === "ok") {
        els.statusBadge.className = "status status-ok";
        els.statusText.textContent = "Сервер готов";
        els.statusBadge.title = `Модель: ${data.model}`;
      } else {
        els.statusBadge.className = "status status-warn";
        els.statusText.textContent = "LLM недоступна";
        els.statusBadge.title = data.model ? `Модель: ${data.model}` : "";
      }
    } catch (_err) {
      els.statusBadge.className = "status status-error";
      els.statusText.textContent = "Сервер недоступен";
      els.statusBadge.title = "";
    }
  }

  // ------------------------------------------------------------------
  // Отправка сообщения
  // ------------------------------------------------------------------
  async function sendMessage(text) {
    const message = text.trim();
    if (!message || isBusy) return;

    clearError();
    els.input.value = "";
    autoResizeInput();
    setBusy(true);

    // Показываем сообщение пользователя и индикатор загрузки.
    appendMessage("user", message);
    const loadingNode = appendMessage("assistant", "", { loading: true });

    // История для запроса — предыдущие сообщения без текущего вопроса.
    const historyForRequest = history.slice(-MAX_HISTORY_FOR_REQUEST);

    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message,
          history: historyForRequest,
          temperature: Number(settings.temperature),
          max_length: Number(settings.maxLength),
        }),
      });

      let data = null;
      try {
        data = await response.json();
      } catch (_err) {
        data = null;
      }

      if (!response.ok || !data || typeof data.reply !== "string") {
        const errorMessage =
          (data && data.error) ||
          `Ошибка сервера (HTTP ${response.status}). Попробуйте ещё раз.`;
        throw new Error(errorMessage);
      }

      // Заменяем индикатор загрузки реальным ответом.
      loadingNode.remove();
      const metaParts = [];
      if (data.model) metaParts.push(data.model);
      if (typeof data.temperature === "number") {
        metaParts.push(`температура ${data.temperature.toFixed(1)}`);
      }
      if (data.truncated) metaParts.push("ответ обрезан по лимиту длины");
      appendMessage("assistant", data.reply, { meta: metaParts.join(" · ") });

      // Сохраняем пару сообщений в историю и localStorage.
      history.push({ role: "user", content: message });
      history.push({ role: "assistant", content: data.reply });
      saveHistory();
    } catch (err) {
      loadingNode.remove();
      const errorMessage =
        err && err.message
          ? err.message
          : "Не удалось связаться с сервером. Проверьте подключение и повторите запрос.";
      // Сообщение об ошибке показываем и в ленте, и в отдельном блоке.
      appendMessage("assistant", errorMessage, { error: true });
      showError(errorMessage);
      // Возвращаем текст вопроса в поле ввода, чтобы можно было повторить.
      if (!els.input.value) {
        els.input.value = message;
        autoResizeInput();
      }
    } finally {
      setBusy(false);
      scrollToBottom();
    }
  }

  // ------------------------------------------------------------------
  // События
  // ------------------------------------------------------------------
  els.form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(els.input.value);
  });

  els.input.addEventListener("input", autoResizeInput);

  els.input.addEventListener("keydown", (event) => {
    // Enter отправляет, Shift+Enter переносит строку.
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage(els.input.value);
    }
  });

  els.clearBtn.addEventListener("click", () => {
    if (isBusy) return;
    history = [];
    saveHistory();
    clearError();
    renderHistory();
    els.input.focus();
  });

  document.querySelectorAll(".suggestion").forEach((btn) => {
    btn.addEventListener("click", () => {
      const question = btn.getAttribute("data-question") || btn.textContent.trim();
      els.input.value = question;
      autoResizeInput();
      sendMessage(question);
    });
  });

  // ------------------------------------------------------------------
  // Инициализация
  // ------------------------------------------------------------------
  applySettingsToUI();
  renderHistory();
  checkHealth();
  autoResizeInput();
  els.input.focus();
})();
