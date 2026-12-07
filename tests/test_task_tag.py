"""同一目标（群/机器人）多个签到任务的回归测试。

只依赖标准库 + utils.task_key / utils.log，不需要 Telegram / Web 依赖。
"""

import sqlite3
import unittest
import uuid

import utils.log as task_log
from utils.task_key import (
    base_identifier,
    normalize_task_tag,
    split_identifier,
    task_identifier,
    task_target,
)


class TaskTagIdentityTestCase(unittest.TestCase):
    def test_plain_identity_matches_legacy_behaviour(self):
        # 无标签时必须与改动前完全一致，否则已有任务与每日状态会失联。
        self.assertEqual(
            task_log.task_identity(1001, "bot", "checkin_bot"),
            (1001, "bot", "checkin_bot"),
        )
        self.assertEqual(
            task_log.task_identity(1001, "chat", 1606760737),
            (1001, "chat", "1606760737"),
        )

    def test_tagged_identities_are_distinct(self):
        a = task_log.task_identity(1001, "chat", "1606760737#签到A")
        b = task_log.task_identity(1001, "chat", "1606760737#冒泡2")
        self.assertNotEqual(a, b)
        self.assertEqual(a[2], "1606760737#签到A")
        self.assertEqual(b[2], "1606760737#冒泡2")

    def test_invalid_chat_identifier_still_rejected(self):
        self.assertIsNone(task_log.task_identity(1001, "chat", "not-a-number#tag"))

    def test_empty_tag_falls_back_to_plain_identifier(self):
        # 空标签等同于无标签，保持与旧行为一致（前端不会生成这种输入）。
        self.assertEqual(
            task_log.task_identity(1001, "chat", "123#"),
            (1001, "chat", "123"),
        )

    def test_tag_normalization(self):
        self.assertEqual(normalize_task_tag(" 签到 A#1 "), "签到A1")
        self.assertEqual(normalize_task_tag(""), "")
        self.assertEqual(normalize_task_tag("a_b c"), "abc")

    def test_task_identifier_backward_compatible(self):
        old = {"user_telegram_id": 1001, "target_chat_id": 1606760737}
        self.assertEqual(task_identifier(old), "1606760737")
        self.assertEqual(task_target(old), 1606760737)

        tagged = dict(old, task_tag="签到A")
        self.assertEqual(task_identifier(tagged), "1606760737#签到A")
        self.assertEqual(task_target(tagged), 1606760737)
        self.assertEqual(split_identifier(task_identifier(tagged)), ("1606760737", "签到A"))
        self.assertEqual(base_identifier("1606760737#签到A"), "1606760737")

    def test_identity_from_config_distinguishes_same_chat(self):
        t1 = {"user_telegram_id": 1001, "target_chat_id": 1606760737,
              "task_tag": "签到A", "message_content": "AAA"}
        t2 = {"user_telegram_id": 1001, "target_chat_id": 1606760737,
              "task_tag": "冒泡2", "message_content": "BBB"}
        self.assertNotEqual(
            task_log.task_identity_from_config(t1),
            task_log.task_identity_from_config(t2),
        )

    def test_job_id_roundtrip_with_tag(self):
        # 每日重调度会按 "_" 反解 job.id，标签里不含下划线即可完整还原。
        for ident in ["1606760737#签到A", "love_69yun69_com_bot", "1606760737"]:
            parts = f"checkin_job_1001_{ident}".split("_")
            self.assertEqual(int(parts[2]), 1001)
            self.assertEqual("_".join(parts[3:]), ident)


class DailyStateWithTagsTestCase(unittest.TestCase):
    """带标签任务在 daily_task_state 里互不冲突，且无需改动表结构。"""

    def setUp(self):
        self.db_uri = f"file:tasktag_{uuid.uuid4().hex}?mode=memory&cache=shared"
        self.keeper = sqlite3.connect(self.db_uri, uri=True, check_same_thread=False)
        self.old_db_file = task_log.DB_FILE
        self.old_data_dir = task_log.DATA_DIR
        self.old_initialized = task_log._db_initialized
        task_log.DB_FILE = self.db_uri
        task_log.DATA_DIR = "."
        task_log._db_initialized = False
        task_log.init_log_db()

    def tearDown(self):
        task_log.DB_FILE = self.old_db_file
        task_log.DATA_DIR = self.old_data_dir
        task_log._db_initialized = self.old_initialized
        self.keeper.close()

    @staticmethod
    def _config():
        return {
            "users": [{"telegram_id": 1001, "nickname": "u"}],
            "chats": [{"chat_id": 1606760737, "chat_title": "测试群"}],
            "checkin_tasks": [
                {"user_telegram_id": 1001, "target_chat_id": 1606760737,
                 "task_tag": "签到A", "message_content": "AAA"},
                {"user_telegram_id": 1001, "target_chat_id": 1606760737,
                 "task_tag": "冒泡2", "message_content": "BBB"},
            ],
        }

    def test_descriptors_resolve_chat_title_from_base_id(self):
        descs = task_log._task_descriptors(self._config())
        self.assertEqual(len(descs), 2)
        self.assertTrue(all(d["target_name"] == "测试群" for d in descs))

    def test_two_tagged_tasks_have_independent_daily_state(self):
        config = self._config()
        date = "2026-12-07"
        task_log.ensure_daily_task_rows(config, date)
        states = task_log.get_daily_task_states(config, date)
        self.assertEqual(len(states), 2)

        i1 = task_log.task_identity_from_config(config["checkin_tasks"][0])
        i2 = task_log.task_identity_from_config(config["checkin_tasks"][1])

        claim1 = task_log.claim_daily_task(i1, "scheduled", state_date=date)
        self.assertTrue(claim1["claimed"])
        # 同群另一个任务仍可独立抢占、不会互相覆盖。
        claim2 = task_log.claim_daily_task(i2, "scheduled", state_date=date)
        self.assertTrue(claim2["claimed"])

        self.assertTrue(task_log.complete_daily_task(
            i1, claim1["token"], True, "ok", state_date=date
        ))
        states = task_log.get_daily_task_states(config, date)
        self.assertEqual(states[i1]["status"], "completed")
        self.assertEqual(states[i2]["status"], "running")

    def test_notification_failure_accepts_tagged_identity(self):
        identity = task_log.task_identity(1001, "chat", "1606760737#签到A")
        task_log.record_notification_failure(identity, "scheduled", "network_error")
        count = self.keeper.execute(
            "SELECT COUNT(*) FROM notification_failures WHERE target_identifier = ?",
            (identity[2],),
        ).fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
