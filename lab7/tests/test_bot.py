"""
Автотесты VK-бота и модуля модели (без реального VK API и без токена).

Запуск из папки lab7:
    python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

LAB7_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if LAB7_DIR not in sys.path:
    sys.path.insert(0, LAB7_DIR)

import bot as bot_module  # noqa: E402
import model as model_module  # noqa: E402


class FakeMessagesAPI:
    """Заглушка vk_api: запоминает отправленные сообщения."""

    def __init__(self):
        self.sent = []

    def send(self, **kwargs):
        self.sent.append(kwargs)
        return len(self.sent)


class FakeVK:
    def __init__(self):
        self.messages = FakeMessagesAPI()


def make_fake_llm(answer="Ответ модели", fail=False, max_history_messages=8):
    """Создаёт фейковую функцию чата с LLM, повторяющую контракт chat_with_llm."""
    calls = []

    def fake_chat(user_message, history=None, max_history_messages=max_history_messages):
        calls.append({"message": user_message, "history_before": list(history or [])})
        if fail:
            raise RuntimeError("LLM недоступна")
        if history is not None:
            history.append({"role": "user", "content": user_message})
            history.append({"role": "assistant", "content": answer})
            if max_history_messages > 0 and len(history) > max_history_messages:
                del history[:-max_history_messages]
        return answer

    fake_chat.calls = calls
    return fake_chat


class TestVKBotCommands(unittest.TestCase):
    def setUp(self):
        self.vk = FakeVK()
        self.llm = make_fake_llm()
        self.bot = bot_module.VKBot(api=self.vk, group_id="123", llm_chat=self.llm)

    def send(self, text, peer_id=42, user_id=42, **kwargs):
        message = {"peer_id": peer_id, "from_id": user_id, "text": text, **kwargs}
        return self.bot.process_message(message)

    def test_start_command(self):
        response = self.send("/start")
        self.assertIn("Привет", response)
        self.assertEqual(len(self.vk.messages.sent), 1)
        self.assertEqual(self.vk.messages.sent[0]["peer_id"], 42)
        self.assertIn("random_id", self.vk.messages.sent[0])
        self.assertEqual(len(self.llm.calls), 0, "Команда /start не должна вызывать LLM")

    def test_help_command(self):
        response = self.send("/help")
        self.assertIn("/clear", response)
        self.assertIn("/start", response)
        self.assertEqual(len(self.llm.calls), 0)

    def test_clear_command_clears_only_user_history(self):
        self.bot.histories[42] = [{"role": "user", "content": "старое"}]
        self.bot.histories[99] = [{"role": "user", "content": "чужое"}]
        response = self.send("/clear", peer_id=42, user_id=42)
        self.assertIn("очищена", response)
        self.assertEqual(self.bot.histories[42], [])
        self.assertEqual(len(self.bot.histories[99]), 1, "История других пользователей не должна меняться")
        self.assertEqual(len(self.llm.calls), 0)

    def test_command_with_community_suffix(self):
        response = self.send("/help@my_community")
        self.assertIn("/start", response)

    def test_unknown_command_goes_to_llm(self):
        response = self.send("/unknown")
        self.assertEqual(response, "Ответ модели")
        self.assertEqual(len(self.llm.calls), 1)


class TestVKBotMessages(unittest.TestCase):
    def setUp(self):
        self.vk = FakeVK()
        self.llm = make_fake_llm(answer="Полезный ответ")
        self.bot = bot_module.VKBot(api=self.vk, group_id="123", llm_chat=self.llm)

    def send(self, text, peer_id=42, user_id=42, **kwargs):
        message = {"peer_id": peer_id, "from_id": user_id, "text": text, **kwargs}
        return self.bot.process_message(message)

    def test_regular_message_calls_llm_and_sends_reply(self):
        response = self.send("Как дела?")
        self.assertEqual(response, "Полезный ответ")
        self.assertEqual(len(self.llm.calls), 1)
        self.assertEqual(self.llm.calls[0]["message"], "Как дела?")
        self.assertEqual(len(self.vk.messages.sent), 1)
        sent = self.vk.messages.sent[0]
        self.assertEqual(sent["message"], "Полезный ответ")
        self.assertEqual(sent["peer_id"], 42)
        self.assertIsInstance(sent["random_id"], int)

    def test_history_is_updated_and_reused(self):
        self.send("Первый вопрос")
        self.send("Второй вопрос")
        self.assertEqual(len(self.llm.calls), 2)
        second_history = self.llm.calls[1]["history_before"]
        self.assertEqual(
            second_history,
            [
                {"role": "user", "content": "Первый вопрос"},
                {"role": "assistant", "content": "Полезный ответ"},
            ],
        )
        self.assertEqual(len(self.bot.histories[42]), 4)

    def test_history_separate_per_user(self):
        self.send("Вопрос от 42", peer_id=42, user_id=42)
        self.send("Вопрос от 99", peer_id=99, user_id=99)
        self.assertEqual(self.llm.calls[1]["history_before"], [])
        self.assertEqual(len(self.bot.histories[42]), 2)
        self.assertEqual(len(self.bot.histories[99]), 2)

    def test_llm_error_is_handled_gracefully(self):
        failing_llm = make_fake_llm(fail=True)
        self.bot.llm_chat = failing_llm
        response = self.send("Вопрос")
        self.assertIn("не удалось получить ответ", response.lower())
        self.assertEqual(len(self.vk.messages.sent), 1)
        self.assertEqual(self.bot.histories.get(42, []), [], "При ошибке история не должна пополняться")

    def test_send_error_does_not_raise(self):
        def broken_send(**kwargs):
            raise ConnectionError("VK недоступен")

        self.vk.messages.send = broken_send
        # Не должно бросать исключение наружу
        self.send("Вопрос")

    def test_empty_message_is_ignored(self):
        self.assertIsNone(self.send("   "))
        self.assertEqual(len(self.vk.messages.sent), 0)
        self.assertEqual(len(self.llm.calls), 0)

    def test_own_and_outgoing_messages_are_ignored(self):
        # Исходящее сообщение (out=1)
        self.assertIsNone(self.send("моё", out=1))
        # Сообщение от сообщества (from_id отрицательный)
        self.assertIsNone(self.send("от бота", user_id=-123))
        # from_id, равный -group_id
        self.assertIsNone(self.send("от сообщества", user_id=-123, peer_id=42))
        self.assertEqual(len(self.vk.messages.sent), 0)
        self.assertEqual(len(self.llm.calls), 0)

    def test_long_message_is_split(self):
        self.bot.llm_chat = make_fake_llm(answer="а" * 9000)
        response = self.send("дай длинный ответ")
        self.assertEqual(len(response), 9000)
        self.assertEqual(len(self.vk.messages.sent), 3)
        self.assertEqual(sum(len(m["message"]) for m in self.vk.messages.sent), 9000)


class TestVKLongPollEvents(unittest.TestCase):
    def setUp(self):
        self.vk = FakeVK()
        self.llm = make_fake_llm(answer="Ок")
        self.bot = bot_module.VKBot(api=self.vk, group_id="123", llm_chat=self.llm)

    def test_process_message_new_event_nested_message(self):
        event = SimpleNamespace(
            type="message_new",
            object={
                "message": {
                    "peer_id": 10,
                    "from_id": 10,
                    "text": "Привет",
                    "out": 0,
                },
                "client_info": {"keyboard": False},
            },
        )
        self.assertEqual(self.bot.process_event(event), "Ок")
        self.assertEqual(len(self.vk.messages.sent), 1)

    def test_process_message_new_event_flat_message(self):
        event = {
            "type": "message_new",
            "object": {"peer_id": 11, "from_id": 11, "text": "Привет", "out": 0},
        }
        self.assertEqual(self.bot.process_event(event), "Ок")

    def test_process_message_new_enum_event(self):
        # VkBotLongPoll возвращает тип события как enum VkBotEventType
        enum_type = SimpleNamespace(value="message_new")
        event = SimpleNamespace(
            type=enum_type,
            object={
                "message": {
                    "peer_id": 12,
                    "from_id": 12,
                    "text": "Привет",
                    "out": 0,
                },
                "client_info": {"keyboard": False},
            },
        )
        self.assertEqual(self.bot.process_event(event), "Ок")
        self.assertEqual(len(self.vk.messages.sent), 1)

    def test_other_events_are_ignored(self):
        event = SimpleNamespace(type="message_typing_state", object={})
        self.assertIsNone(self.bot.process_event(event))
        self.assertEqual(len(self.vk.messages.sent), 0)


class TestConfig(unittest.TestCase):
    def test_missing_token_raises_clear_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(bot_module.ConfigError) as ctx:
                bot_module.load_config(env_file="/nonexistent/.env")
            self.assertIn("VK_GROUP_TOKEN", str(ctx.exception))

    def test_reads_env_variables(self):
        env = {
            "VK_GROUP_TOKEN": "test-token",
            "VK_GROUP_ID": "555",
            "OPENCODE_MODEL": "opencode-go/test-model",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            cfg = bot_module.load_config(env_file="/nonexistent/.env")
        self.assertEqual(cfg["VK_GROUP_TOKEN"], "test-token")
        self.assertEqual(cfg["VK_GROUP_ID"], "555")
        self.assertEqual(cfg["OPENCODE_MODEL"], "opencode-go/test-model")


class TestModelModule(unittest.TestCase):
    def test_llm_service_chat_builds_request(self):
        service = model_module.LLMService()
        self.assertEqual(service.model, os.getenv("OPENCODE_MODEL", "opencode-go/deepseek-v4.1-flash"))
        self.assertTrue(service.sys_prompt, "Системный промпт должен быть загружен")

        with mock.patch.object(model_module, "opencode_chat_with_history", return_value="  Привет!  ") as mocked:
            answer = service.chat("Здравствуйте", [{"role": "user", "content": "ранее"}])
        self.assertEqual(answer, "Привет!")
        args, kwargs = mocked.call_args
        self.assertEqual(args[0], "Здравствуйте")
        self.assertEqual(args[1], [{"role": "user", "content": "ранее"}])
        self.assertEqual(kwargs["system_prompt"], service.sys_prompt)
        self.assertEqual(kwargs["model"], service.model)

    def test_llm_service_error_wrapped_in_runtime_error(self):
        service = model_module.LLMService()
        with mock.patch.object(model_module, "opencode_chat_with_history", side_effect=RuntimeError("нет сети")):
            with self.assertRaises(RuntimeError):
                service.chat("вопрос", [])

    def test_chat_with_llm_updates_and_trims_history(self):
        fake_service = mock.MagicMock()
        fake_service.chat.return_value = "ответ"
        history = []
        with mock.patch.object(model_module, "get_llm_service", return_value=fake_service):
            for i in range(3):
                result = model_module.chat_with_llm(f"вопрос {i}", history, max_history_messages=4)
                self.assertEqual(result, "ответ")
        self.assertEqual(len(history), 4)
        self.assertEqual(history[0], {"role": "user", "content": "вопрос 1"})
        self.assertEqual(history[-1], {"role": "assistant", "content": "ответ"})

    def test_chat_with_llm_does_not_modify_history_on_error(self):
        fake_service = mock.MagicMock()
        fake_service.chat.side_effect = RuntimeError("сбой")
        history = [{"role": "user", "content": "старое"}]
        with mock.patch.object(model_module, "get_llm_service", return_value=fake_service):
            with self.assertRaises(RuntimeError):
                model_module.chat_with_llm("новое", history)
        self.assertEqual(history, [{"role": "user", "content": "старое"}])


if __name__ == "__main__":
    unittest.main(verbosity=2)
