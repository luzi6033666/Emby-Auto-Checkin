"""任务标识工具：让同一个目标（群 / 机器人）可以配置多个签到任务。

零依赖，可被 ``utils.log``、调度器、Web 层安全导入。

任务可带一个可选的 ``task_tag``，标识形如 ``群ID#标签``。无标签时标识就是
纯目标 ID，与旧版完全一致，因此已有的任务、每日状态记录和调度作业身份不变。
``daily_task_state.target_identifier`` 是 TEXT 列，可直接存放带标签的标识，
无需改动数据库 schema。
"""

import re


def normalize_task_tag(raw):
    """清洗任务标签，只保留字母/数字/中文，最多 16 个字符。

    去掉空格、#、下划线等，避免干扰调度 job id 的反解与标识比较。
    无标签时返回空字符串。
    """
    return re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]', '', (raw or '').strip())[:16]


def task_identifier(task):
    """任务的唯一标识字符串：``群ID#标签`` / ``机器人名#标签`` / 纯目标。"""
    if not isinstance(task, dict):
        return ''
    base = task.get('bot_username') or task.get('target_chat_id') or ''
    tag = normalize_task_tag(task.get('task_tag'))
    return f"{base}#{tag}" if tag else str(base)


def split_identifier(value):
    """把任务标识拆成 ``(纯目标, 标签)``；无标签时标签为空字符串。"""
    raw = str(value if value is not None else '').strip()
    if '#' in raw:
        base, tag = raw.split('#', 1)
        return base.strip(), normalize_task_tag(tag)
    return raw, ''


def base_identifier(value):
    """不带标签的纯目标，可直接交给 Telegram ``get_entity`` 查找。"""
    return split_identifier(value)[0]


def task_target(task):
    """任务配置里的真实目标：纯 chat_id / bot_username，不含标签。"""
    if not isinstance(task, dict):
        return None
    return task.get('bot_username') or task.get('target_chat_id')
