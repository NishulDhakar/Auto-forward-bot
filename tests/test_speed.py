"""Offline tests for the concurrency and caching speedups."""
import asyncio
import os
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

os.environ.update(BOT_TOKEN='123456:offline-test-token', SUPER_ADMIN_ID='1',
                  SUPABASE_URL='https://example.supabase.co', SUPABASE_KEY='offline-key',
                  TELEGRAM_API_ID='12345', TELEGRAM_API_HASH='offline-hash')

from telegram import Update, Message, Chat
from datetime import datetime, timezone

from bot.utils import userbot_manager as manager
from bot.utils.update_processor import PerChatUpdateProcessor


def _update(uid: int, chat_id: int) -> Update:
    chat = Chat(chat_id, 'private')
    msg = Message(uid, datetime.now(timezone.utc), chat, text='x')
    return Update(uid, message=msg)


class UpdateProcessorTests(unittest.IsolatedAsyncioTestCase):
    async def test_different_chats_run_in_parallel(self):
        proc = PerChatUpdateProcessor(16)
        start = time.perf_counter()
        await asyncio.gather(*(proc.process_update(_update(i, 100 + i), asyncio.sleep(0.2))
                               for i in range(5)))
        self.assertLess(time.perf_counter() - start, 0.5)

    async def test_same_chat_stays_in_order(self):
        proc = PerChatUpdateProcessor(16)
        order = []

        async def job(n, delay):
            await asyncio.sleep(delay)
            order.append(n)

        await asyncio.gather(proc.process_update(_update(1, 7), job(1, 0.1)),
                             proc.process_update(_update(2, 7), job(2, 0)),
                             proc.process_update(_update(3, 7), job(3, 0)))
        self.assertEqual(order, [1, 2, 3])
        self.assertEqual(proc._locks, {})  # idle locks are dropped

    async def test_updates_without_chat_still_run(self):
        proc = PerChatUpdateProcessor(4)
        done = []

        async def job():
            done.append(True)

        await proc.process_update(object(), job())
        self.assertEqual(done, [True])


class SourceAdminCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_channel_posts_skip_database_when_cached(self):
        manager._source_admins_cache.clear()
        with patch.object(manager.channels_db, 'get_admins_by_source_channel', return_value=[5]) as read:
            self.assertEqual(await manager.get_cached_source_admins(-100), [5])
            self.assertEqual(await manager.get_cached_source_admins(-100), [5])
            read.assert_called_once_with(-100)
            manager.invalidate_cache(5)
            await manager.get_cached_source_admins(-100)
            self.assertEqual(read.call_count, 2)


if __name__ == '__main__':
    unittest.main()
