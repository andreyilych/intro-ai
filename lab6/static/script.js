/* ==========================================================================
   Лабораторная работа №6 — клиентская логика чата.
   Отправка сообщений без перезагрузки (fetch), отображение истории из БД,
   индикатор загрузки, обработка ошибок и очистка истории.
   ========================================================================== */
(function () {
    "use strict";

    const chatBox = document.getElementById("chat-box");
    const form = document.getElementById("chat-form");
    const input = document.getElementById("user-input");
    const sendBtn = document.getElementById("send-btn");
    const errorBanner = document.getElementById("error-banner");
    const clearBtn = document.getElementById("clear-btn");
    const modal = document.getElementById("confirm-modal");
    const cancelClearBtn = document.getElementById("cancel-clear");
    const confirmClearBtn = document.getElementById("confirm-clear");
    const historyScript = document.getElementById("initial-history");

    let history = [];
    try {
        history = JSON.parse(historyScript.textContent || "[]");
    } catch (err) {
        console.error("Не удалось прочитать историю чата:", err);
        history = [];
    }
    let isSending = false;

    // ------------------------------------------------------------------
    // Вспомогательные функции
    // ------------------------------------------------------------------

    /** Экранирует HTML-спецсимволы. */
    function escapeHtml(text) {
        return String(text)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    /**
     * Безопасное форматирование ответа ассистента:
     * блоки кода ```...```, встроенный `код` и **жирный** текст.
     */
    function formatAssistantText(rawText) {
        const escaped = escapeHtml(rawText);
        const blocks = [];
        let text = escaped.replace(/```([\s\S]*?)```/g, function (_match, code) {
            const trimmed = code.replace(/^[a-zA-Z0-9_+-]*\n/, "");
            const index = blocks.length;
            blocks.push("<pre><code>" + trimmed.replace(/\n$/, "") + "</code></pre>");
            return "\u0000BLOCK" + index + "\u0000";
        });
        text = text.replace(/`([^`\n]+)`/g, "<code>$1</code>");
        text = text.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
        text = text.replace(/\u0000BLOCK(\d+)\u0000/g, function (_match, idx) {
            return blocks[Number(idx)];
        });
        return text;
    }

    /** Форматирует ISO-время в локальное ЧЧ:ММ. */
    function formatTime(isoString) {
        if (!isoString) return "";
        const date = new Date(isoString);
        if (isNaN(date.getTime())) return "";
        return date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
    }

    function scrollToBottom() {
        chatBox.scrollTop = chatBox.scrollHeight;
    }

    function showError(message) {
        errorBanner.textContent = message;
        errorBanner.hidden = false;
    }

    function hideError() {
        errorBanner.hidden = true;
        errorBanner.textContent = "";
    }

    /** Создаёт DOM-элемент сообщения (без innerHTML для пользовательского ввода). */
    function createMessageElement(role, text, timestamp, isError) {
        const row = document.createElement("div");
        row.className = "message-row " + (role === "user" ? "user" : "assistant");

        const avatar = document.createElement("div");
        avatar.className = "avatar " + (role === "user" ? "user" : "bot");
        avatar.setAttribute("aria-hidden", "true");
        avatar.textContent = role === "user" ? "Вы" : "AI";

        const content = document.createElement("div");
        content.className = "bubble" + (isError ? " error" : "");

        if (role === "user" || isError) {
            content.textContent = text;
        } else {
            content.innerHTML = formatAssistantText(text);
        }

        const time = formatTime(timestamp);
        if (time) {
            const meta = document.createElement("div");
            meta.className = "message-meta";
            meta.textContent = time;
            content.appendChild(meta);
        }

        row.appendChild(avatar);
        row.appendChild(content);
        return row;
    }

    function createTypingElement() {
        const row = document.createElement("div");
        row.className = "message-row assistant typing";
        row.id = "typing-indicator";

        const avatar = document.createElement("div");
        avatar.className = "avatar bot";
        avatar.setAttribute("aria-hidden", "true");
        avatar.textContent = "AI";

        const bubble = document.createElement("div");
        bubble.className = "bubble";
        bubble.setAttribute("aria-label", "Ассистент печатает");
        for (let i = 0; i < 3; i += 1) {
            const dot = document.createElement("span");
            dot.className = "typing-dot";
            bubble.appendChild(dot);
        }

        row.appendChild(avatar);
        row.appendChild(bubble);
        return row;
    }

    function renderEmptyState() {
        const wrapper = document.createElement("div");
        wrapper.className = "empty-state";
        wrapper.id = "empty-state";
        wrapper.innerHTML =
            '<div class="empty-icon" aria-hidden="true">' +
            '<svg viewBox="0 0 24 24" width="32" height="32">' +
            '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-5 4v-4.2A2.5 2.5 0 0 1 4 12.5v-7z" fill="currentColor" opacity="0.85"/>' +
            '<circle cx="8.5" cy="9" r="1.2" fill="#fff"/>' +
            '<circle cx="12" cy="9" r="1.2" fill="#fff"/>' +
            '<circle cx="15.5" cy="9" r="1.2" fill="#fff"/>' +
            "</svg></div>" +
            "<h2>Начните диалог</h2>" +
            "<p>Задайте вопрос ассистенту — он ответит с учётом последних сообщений, а история сохранится в базе данных.</p>";
        chatBox.appendChild(wrapper);
    }

    function removeEmptyState() {
        const empty = document.getElementById("empty-state");
        if (empty) empty.remove();
    }

    /** Полная перерисовка ленты по массиву истории. */
    function renderHistory() {
        chatBox.innerHTML = "";
        if (!history.length) {
            renderEmptyState();
            return;
        }
        history.forEach(function (entry) {
            chatBox.appendChild(createMessageElement("user", entry.user_message, entry.timestamp));
            chatBox.appendChild(createMessageElement("assistant", entry.llm_reply, entry.timestamp));
        });
        scrollToBottom();
    }

    function autoResizeInput() {
        input.style.height = "auto";
        input.style.height = Math.min(input.scrollHeight, 140) + "px";
    }

    function setSendingState(sending) {
        isSending = sending;
        sendBtn.disabled = sending;
        input.disabled = sending;
        if (!sending) {
            input.focus();
        }
    }

    // ------------------------------------------------------------------
    // Отправка сообщения
    // ------------------------------------------------------------------
    async function sendMessage(rawMessage) {
        const message = rawMessage.trim();
        if (!message || isSending) return;

        hideError();
        removeEmptyState();

        // Сразу показываем сообщение пользователя.
        const nowIso = new Date().toISOString();
        chatBox.appendChild(createMessageElement("user", message, nowIso));

        // Индикатор загрузки.
        const typing = createTypingElement();
        chatBox.appendChild(typing);
        scrollToBottom();

        input.value = "";
        autoResizeInput();
        setSendingState(true);

        try {
            const response = await fetch("/chat", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ message: message }),
            });

            let data = {};
            try {
                data = await response.json();
            } catch (_err) {
                data = {};
            }

            if (!response.ok) {
                throw new Error(data.error || "Ошибка сервера (" + response.status + ")");
            }
            if (typeof data.reply !== "string" || !data.reply.trim()) {
                throw new Error("Сервер вернул пустой ответ");
            }

            typing.remove();
            chatBox.appendChild(createMessageElement("assistant", data.reply, data.timestamp));

            history.push({
                id: data.id,
                user_message: message,
                llm_reply: data.reply,
                timestamp: data.timestamp,
            });
        } catch (err) {
            typing.remove();
            const errorText = err && err.message ? err.message : "Неизвестная ошибка";
            chatBox.appendChild(
                createMessageElement(
                    "assistant",
                    "Не удалось получить ответ: " + errorText,
                    null,
                    true
                )
            );
            showError("Ошибка: " + errorText);
        } finally {
            setSendingState(false);
            scrollToBottom();
        }
    }

    // ------------------------------------------------------------------
    // Очистка истории
    // ------------------------------------------------------------------
    function openModal() {
        modal.hidden = false;
        confirmClearBtn.disabled = false;
        cancelClearBtn.focus();
    }

    function closeModal() {
        modal.hidden = true;
    }

    async function clearHistory() {
        confirmClearBtn.disabled = true;
        confirmClearBtn.textContent = "Удаление…";
        try {
            const response = await fetch("/history", { method: "DELETE" });
            let data = {};
            try {
                data = await response.json();
            } catch (_err) {
                data = {};
            }
            if (!response.ok) {
                throw new Error(data.error || "Не удалось очистить историю");
            }
            history = [];
            hideError();
            renderEmptyState();
            closeModal();
        } catch (err) {
            closeModal();
            showError("Ошибка: " + (err && err.message ? err.message : "неизвестная ошибка"));
        } finally {
            confirmClearBtn.disabled = false;
            confirmClearBtn.textContent = "Удалить всё";
        }
    }

    // ------------------------------------------------------------------
    // Обработчики событий
    // ------------------------------------------------------------------
    form.addEventListener("submit", function (event) {
        event.preventDefault();
        sendMessage(input.value);
    });

    input.addEventListener("input", autoResizeInput);

    input.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            sendMessage(input.value);
        }
    });

    clearBtn.addEventListener("click", function () {
        if (isSending) return;
        if (!history.length) {
            showError("История чата уже пуста.");
            return;
        }
        openModal();
    });

    cancelClearBtn.addEventListener("click", closeModal);
    confirmClearBtn.addEventListener("click", clearHistory);

    modal.addEventListener("click", function (event) {
        if (event.target.hasAttribute("data-close-modal")) {
            closeModal();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !modal.hidden) {
            closeModal();
        }
    });

    // Начальная загрузка истории из БД.
    renderHistory();
    autoResizeInput();
    input.focus();
})();
