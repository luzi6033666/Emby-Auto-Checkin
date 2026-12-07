"""同一群多个任务在 Web API 上的端到端回归测试。"""

import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import utils.config as config_module
import utils.log as task_log


class TaskTagWebApiTestCase(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        tmp = tempfile.mkdtemp()
        self.stack.enter_context(patch.object(config_module, 'DATA_DIR', tmp))
        self.stack.enter_context(patch.object(
            config_module, 'CONFIG_FILE', str(Path(tmp) / 'config.json')
        ))
        self.stack.enter_context(patch.object(task_log, 'DATA_DIR', tmp))
        self.stack.enter_context(patch.object(task_log, 'DB_FILE', str(Path(tmp) / 'log.db')))
        self.stack.enter_context(patch.object(task_log, '_db_initialized', False))

        self.config = {
            'api_id': '1',
            'api_hash': 'hash',
            'scheduler_enabled': True,
            'users': [{'telegram_id': 1, 'nickname': 'User',
                       'session_name': 'session', 'status': 'logged_in'}],
            'bots': [],
            'chats': [{'chat_id': -100, 'chat_title': '测试群',
                       'strategy_identifier': 'send_custom_message'}],
            'checkin_tasks': [],
            'scheduler_time_slots': [config_module._get_default_time_slot()],
        }
        config_module.save_config(self.config)

        import webapp.api as api_module
        import webapp.views as views_module
        from webapp import create_app

        self.app = create_app()
        self.app.config.update(TESTING=True, LOGIN_DISABLED=True)
        self.client = self.app.test_client()
        self.stack.enter_context(patch.object(
            api_module, 'current_user', Mock(is_authenticated=True)
        ))
        self.stack.enter_context(patch.object(api_module, 'notify_scheduler_to_reconcile'))
        self.stack.enter_context(patch.object(
            views_module, 'get_scheduler_task_schedules',
            return_value={'available': False, 'tasks': []}
        ))

    def tearDown(self):
        self.stack.close()

    @staticmethod
    def _tasks():
        return config_module.load_config()['checkin_tasks']

    def _add(self, tag, message):
        return self.client.post('/api/tasks/add_batch', data={
            'user_telegram_ids[]': ['1'],
            'targets[]': ['chat:-100'],
            'selected_time_slot_id': '1',
            'message_content': message,
            'task_tag': tag,
        })

    def test_same_chat_allows_multiple_distinct_tags(self):
        r1 = self._add('签到A', 'AAA')
        self.assertTrue(r1.get_json()['success'], r1.get_json())
        r2 = self._add('冒泡2', 'BBB')
        self.assertTrue(r2.get_json()['success'], r2.get_json())

        tasks = self._tasks()
        self.assertEqual(len(tasks), 2)
        self.assertEqual({t['message_content'] for t in tasks}, {'AAA', 'BBB'})

        # 相同标签仍应被去重拒绝。
        r3 = self._add('签到A', 'CCC')
        self.assertFalse(r3.get_json()['success'])
        self.assertEqual(len(self._tasks()), 2)

    def test_untagged_task_still_collides(self):
        # 不填标签时保持旧行为：同一目标只能有一个任务。
        self.assertTrue(self._add('', 'AAA').get_json()['success'])
        self.assertFalse(self._add('', 'BBB').get_json()['success'])
        self.assertEqual(len(self._tasks()), 1)

    def test_update_message_targets_only_one_tag(self):
        self._add('签到A', 'AAA')
        self._add('冒泡2', 'BBB')

        resp = self.client.post('/api/tasks/update_message', data={
            'user_telegram_id': '1',
            'identifier': '-100#冒泡2',
            'message_content': 'NEW',
        })
        self.assertTrue(resp.get_json()['success'], resp.get_json())
        contents = {t.get('task_tag'): t.get('message_content') for t in self._tasks()}
        self.assertEqual(contents, {'签到A': 'AAA', '冒泡2': 'NEW'})

    def test_set_enabled_and_delete_target_only_one_tag(self):
        self._add('签到A', 'AAA')
        self._add('冒泡2', 'BBB')
        ident = '-100#签到A'

        resp = self.client.post('/api/tasks/set_enabled', json={
            'enabled': False,
            'tasks': [{'user_telegram_id': 1, 'target_type': 'chat', 'identifier': ident}],
        })
        self.assertTrue(resp.get_json()['success'], resp.get_json())
        states = {t['task_tag']: t['enabled'] for t in self._tasks()}
        self.assertEqual(states, {'签到A': False, '冒泡2': True})

        resp = self.client.post('/api/tasks/delete_batch', json={
            'tasks': [{'user_telegram_id': 1, 'identifier': ident}],
        })
        self.assertTrue(resp.get_json()['success'], resp.get_json())
        tasks = self._tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['task_tag'], '冒泡2')

    def test_tasks_page_shows_tag_column(self):
        self._add('签到A', 'AAA')
        resp = self.client.get('/tasks')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('任务标签', resp.get_data(as_text=True))
        self.assertIn('签到A', resp.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
