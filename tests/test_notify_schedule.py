"""Тесты расписания рассылки и повторной отправки событийных уведомлений."""

import unittest
from datetime import datetime, timedelta

from src.operations import notify_operations as notify_ops
from src.operations.notify_operations import is_schedule_due


class ScheduleTest(unittest.TestCase):
    DAILY = {'freq': 'daily', 'time': '18:19', 'interval': 1,
             'days': [0, 1, 2, 3, 4], 'day_of_month': 1}

    def test_daily_sends_on_start_day_when_time_passed(self):
        # Программу запустили в 18:05, время рассылки 18:19, отправок ещё не было.
        now = datetime(2027, 1, 1, 18, 20)
        self.assertTrue(is_schedule_due(self.DAILY, now, None, now - timedelta(minutes=15)))

    def test_daily_not_repeated_same_day(self):
        now = datetime(2027, 1, 1, 18, 30)
        last_sent = datetime(2027, 1, 1, 18, 19, 30)
        self.assertFalse(is_schedule_due(self.DAILY, now, last_sent))

    def test_interval_waits_after_start(self):
        schedule = {'freq': 'minutes', 'interval': 5}
        started = datetime(2027, 1, 1, 18, 0)
        self.assertFalse(is_schedule_due(schedule, started + timedelta(minutes=1), None, started))
        self.assertTrue(is_schedule_due(schedule, started + timedelta(minutes=5), None, started))


class EventRetryTest(unittest.TestCase):
    def setUp(self):
        self.ops = notify_ops.NotifyOperations(_FakeApp())
        # Первый снимок после запуска уже сделан: проверяем события, а не старт.
        self.ops._error_snapshot_ready = True
        self.notify = {'send_on_errors': True, 'send_on_refresh': False}
        self.settings = object()
        self._original = notify_ops.send_event_message
        self.calls = []

    def tearDown(self):
        notify_ops.send_event_message = self._original

    def _failed_item(self):
        return {
            'name': 'Sales Daily', 'status': 'Failed',
            'last_refresh': {'status': 'Failed', 'endTime': '2026-12-31T09:02:05Z'},
        }

    def test_failed_send_is_retried_and_repeated_after_recovery(self):
        def send(settings, subject, plain, html_text, log=None):
            self.calls.append(subject)
            return {'telegram': self.result}

        notify_ops.send_event_message = send

        self.result = (False, 'нет сети')
        self.ops._check_error_events([self._failed_item()], self.settings, self.notify)
        self.assertEqual(self.ops._notified_error_keys, {})

        self.result = (True, 'отправлено')
        self.ops._check_error_events([self._failed_item()], self.settings, self.notify)
        self.assertEqual(self.ops._notified_error_keys,
                         {'Sales Daily': '2026-12-31T09:02:05Z'})
        sent_count = len(self.calls)

        # Без изменений повторно не шлём.
        self.ops._check_error_events([self._failed_item()], self.settings, self.notify)
        self.assertEqual(len(self.calls), sent_count)

        # Сбой прошёл и появился снова — сообщение уходит ещё раз.
        ok_item = {'name': 'Sales Daily', 'status': 'Completed',
                   'last_refresh': {'status': 'Completed', 'endTime': '2026-12-31T10:00:00Z'}}
        self.ops._check_error_events([ok_item], self.settings, self.notify)
        self.assertEqual(self.ops._notified_error_keys, {})
        self.ops._check_error_events([self._failed_item()], self.settings, self.notify)
        self.assertEqual(len(self.calls), sent_count + 1)

    def test_startup_does_not_send_existing_errors(self):
        def send(settings, subject, plain, html_text, log=None):
            self.calls.append(subject)
            return {'telegram': (True, 'отправлено')}

        notify_ops.send_event_message = send
        self.ops._error_snapshot_ready = False
        self.ops._check_error_events([self._failed_item()], self.settings, self.notify)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ops._notified_error_keys,
                         {'Sales Daily': '2026-12-31T09:02:05Z'})

        # После старта новый сбой отправляется.
        failed_again = self._failed_item()
        failed_again['last_refresh'] = dict(failed_again['last_refresh'],
                                            endTime='2026-12-31T11:15:00Z')
        self.ops._check_error_events([failed_again], self.settings, self.notify)
        self.assertEqual(len(self.calls), 1)

    def test_repeated_failure_with_new_time_sends_again(self):
        def send(settings, subject, plain, html_text, log=None):
            self.calls.append(subject)
            return {'telegram': (True, 'отправлено')}

        notify_ops.send_event_message = send
        self.ops._check_error_events([self._failed_item()], self.settings, self.notify)
        self.assertEqual(len(self.calls), 1)

        # Тот же датасет снова упал после нового обновления.
        failed_again = self._failed_item()
        failed_again['last_refresh'] = dict(failed_again['last_refresh'],
                                            endTime='2026-12-31T11:15:00Z')
        self.ops._check_error_events([failed_again], self.settings, self.notify)
        self.assertEqual(len(self.calls), 2)

        # Тот же сбой ещё раз — без повтора.
        self.ops._check_error_events([failed_again], self.settings, self.notify)
        self.assertEqual(len(self.calls), 2)


class _FixedDatetime(datetime):
    current = None

    @classmethod
    def now(cls, tz=None):
        return cls.current


class _FakeSettings:
    def __init__(self, notify):
        self._notify = notify

    def section(self, name):
        return self._notify if name == 'notify' else {}


class ScheduleTickTest(unittest.TestCase):
    def setUp(self):
        self.ops = notify_ops.NotifyOperations(_FakeApp())
        self.notify = {
            'schedule_enabled': True,
            'schedule': {'freq': 'daily', 'time': '18:19', 'interval': 1,
                         'days': [0, 1, 2, 3, 4], 'day_of_month': 1},
        }
        self.calls = []
        self.result = (True, 'отправлено')
        self._orig = (notify_ops.SettingsManager, notify_ops.send_summary, notify_ops.datetime)
        notify_ops.SettingsManager = lambda: _FakeSettings(self.notify)

        def fake_send(app, channels=None, kind='Ручная отправка'):
            self.calls.append(_FixedDatetime.current)
            return {'telegram': self.result}

        notify_ops.send_summary = fake_send
        notify_ops.datetime = _FixedDatetime

    def tearDown(self):
        notify_ops.SettingsManager, notify_ops.send_summary, notify_ops.datetime = self._orig

    def test_failed_send_is_not_marked_and_retried(self):
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 20)
        self.result = (False, 'таймаут сети')
        self.ops.apply_settings()
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.ops._schedule_last_sent)

        # Через минуту повторять рано.
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 21)
        self.ops._tick()
        self.assertEqual(len(self.calls), 1)

        # После паузы повтор удался.
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 26)
        self.result = (True, 'отправлено')
        self.ops._tick()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.ops._schedule_last_sent, datetime(2027, 1, 1, 18, 26))

        # В тот же день больше не шлём.
        _FixedDatetime.current = datetime(2027, 1, 1, 19, 0)
        self.ops._tick()
        self.assertEqual(len(self.calls), 2)

    def test_changed_schedule_time_sends_same_day(self):
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 20)
        self.ops.apply_settings()
        self.assertEqual(len(self.calls), 1)

        # Пользователь перенёс время на 18:53 — в тот же день сводка уидёт.
        self.notify['schedule'] = dict(self.notify['schedule'], time='18:53')
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 54)
        self.ops.apply_settings()
        self.assertEqual(len(self.calls), 2)

    def test_unchanged_schedule_does_not_resend(self):
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 20)
        self.ops.apply_settings()
        # Сохранили другие настройки, расписание то же — повторно не шлём.
        _FixedDatetime.current = datetime(2027, 1, 1, 18, 30)
        self.ops.apply_settings()
        self.assertEqual(len(self.calls), 1)


class _FakeApp:
    current_mode = 'service'

    def log_message(self, text):
        pass


if __name__ == '__main__':
    unittest.main()
