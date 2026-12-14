"""Exercise wake-up transitions through Flask with an isolated SQLite database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from types import SimpleNamespace
import os
import unittest
from unittest.mock import Mock, patch

from flask_sqlalchemy import SQLAlchemy
from flask import template_rendered

database = TemporaryDirectory()
original_init = SQLAlchemy.__init__


def bind_test_database(self, flask_app, **kwargs):
    path = (Path(database.name) / 'alarms.sqlite').as_posix()
    flask_app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{path}'
    original_init(self, flask_app, **kwargs)


with patch.dict(os.environ, DATABASE_URL='', GOOGLE_API_KEY=''), patch('dotenv.load_dotenv'), \
        patch.object(SQLAlchemy, '__init__', bind_test_database):
    from alarm_app import main as app_module
    from alarm_app.main import AlarmDailyRecord, NidoneeruState, User, app, db

from alarm_app.actions import alarm_cycle, alarms, dashboard


def tearDownModule():
    with app.app_context():
        db.engine.dispose()
    database.cleanup()


class AlarmTimingTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_790_000_000
        self.schedule = Mock(return_value=True)
        self.device = Mock()
        self.push = Mock()
        self.line = Mock()
        self.notification_job = self.enterContext(patch(
            'alarm_app.actions.line_notifications.schedule_notification', return_value=True))
        frozen_datetime = Mock(wraps=datetime)
        frozen_datetime.now.side_effect = lambda tz: datetime.fromtimestamp(self.now, tz)
        for target, attribute, replacement in (
            (alarm_cycle, 'time', SimpleNamespace(time=lambda: self.now)),
            (alarms, 'datetime', frozen_datetime),
            (alarm_cycle, 'schedule_qstash', self.schedule),
            (alarm_cycle, 'trigger_device_alarm', self.device),
            (alarm_cycle, 'send_web_push', self.push),
            (alarm_cycle, 'generate_and_send_shame', self.line),
        ):
            self.enterContext(patch.object(target, attribute, replacement))
        with app.app_context():
            db.drop_all()
            db.create_all()
            user = User(username='fixture', password='unused', grace_period=5)
            db.session.add(user)
            db.session.flush()
            self.user_id = user.id
            db.session.add(NidoneeruState(user_id=user.id, level=1, experience=90))
            db.session.commit()
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = str(self.user_id)
            session['_fresh'] = True

    def status(self):
        return self.client.get('/alarm/status').json

    def last_job(self):
        path, user_id, delay = self.schedule.call_args.args
        payload = dict(self.schedule.call_args.kwargs)
        payload.pop('failure', None)
        return path, {'user_id': user_id, **payload}, delay

    def configure(self, minutes='10'):
        response = self.client.post('/set', data={'delay_minutes': minutes})
        self.assertEqual(response.status_code, 200)
        return self.last_job()

    def deliver(self, job):
        path, payload, _ = job
        with app.test_client() as client:
            return client.post(path, json=payload)

    def initial_challenge(self):
        job = self.configure()
        self.now += job[2]
        result = self.deliver(job).json
        self.assertEqual(result['alarm_started_at'], self.now + 60)
        self.assertEqual(result['alarm_deadline_at'], self.now + 360)
        self.now += 60
        return job, self.last_job()

    def answer(self, phase, version):
        details = {'expected_phase': phase}
        if version is not None:
            details['expected_version'] = str(version)
        return self.client.post('/reset', data=details)

    def test_reconfigure_same_time_and_cancel_invalidate_old_jobs(self):
        old = self.configure()
        current = self.configure()
        self.assertNotEqual(old[1]['expected_version'], current[1]['expected_version'])
        self.assertEqual(old[1]['expected_timestamp'], current[1]['expected_timestamp'])
        self.assertEqual(current[2], 540)
        self.now += current[2]
        self.assertEqual(self.deliver(old).status_code, 200)
        self.device.assert_not_called()
        self.assertEqual(self.deliver(current).status_code, 200)
        self.device.assert_called_once()
        self.client.post('/set', data={'disable_alarm': '1'})
        self.configure()
        self.deliver(current)
        self.device.assert_called_once()
        self.assertEqual(self.status()['alarm_phase'], 'scheduled')

    def test_save_time_while_off_then_enable_disable_and_enable_again(self):
        response = self.client.post('/set', data={'enable_alarm': '1'})
        self.assertEqual(response.status_code, 400)
        response = self.client.post('/set', data={'alarm_time': '22:00', 'save_time': '1'})
        self.assertEqual(response.json, {'success': True, 'is_active': False, 'alarm_time': '22:00'})
        self.schedule.assert_not_called()

        self.assertTrue(self.client.post('/set', data={'enable_alarm': '1'}).json['is_active'])
        first_job = self.last_job()
        self.assertTrue(self.client.post('/set', data={'enable_alarm': '1'}).json['is_active'])
        self.schedule.assert_called_once()

        self.assertFalse(self.client.post('/set', data={'disable_alarm': '1'}).json['is_active'])
        self.assertEqual(self.status()['alarm_time'], '22:00')
        self.assertTrue(self.client.post('/set', data={'enable_alarm': '1'}).json['is_active'])
        self.assertNotEqual(first_job[1]['expected_version'], self.last_job()[1]['expected_version'])

    def test_editing_while_on_reschedules_and_separates_publish_failure_from_save(self):
        self.client.post('/set', data={'alarm_time': '07:00'})
        first_job = self.last_job()
        response = self.client.post('/set', data={'alarm_time': '08:00', 'save_time': '1'})
        self.assertTrue(response.json['is_active'])
        self.assertNotEqual(first_job[1]['expected_version'], self.last_job()[1]['expected_version'])

        self.schedule.return_value = False
        response = self.client.post('/set', data={'alarm_time': '09:00', 'save_time': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['reservation_failed'])
        self.assertFalse(self.status()['is_active'])
        self.assertEqual(self.status()['alarm_time'], '09:00')
        response = self.client.post('/set', data={'enable_alarm': '1'})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json['error'], 'alarm_reservation_failed')
        self.assertEqual(self.status()['alarm_time'], '09:00')

    def test_activation_exposes_only_safe_failure_details(self):
        from alarm_app import services

        self.client.post('/set', data={'alarm_time': '22:00', 'save_time': '1'})
        with patch.object(alarm_cycle, 'schedule_qstash', services.schedule_qstash):
            with patch.dict(os.environ, QSTASH_TOKEN='', APP_BASE_URL=''):
                response = self.client.post('/set', data={'enable_alarm': '1'})
                self.assertEqual(response.json['reservation_failure'], {'category': 'missing_configuration'})
            with patch.dict(os.environ, QSTASH_TOKEN='mock-token', APP_BASE_URL='https://example.test'):
                for status, category in ((401, 'authentication'), (429, 'rate_limit'), (400, 'request_rejected')):
                    with self.subTest(status=status), patch.object(services.requests, 'post') as publish:
                        publish.return_value = SimpleNamespace(status_code=status, headers={})
                        response = self.client.post('/set', data={'enable_alarm': '1'})
                        self.assertEqual(response.status_code, 503)
                        self.assertEqual(response.json['reservation_failure'], {'category': category, 'status': status})
                        self.assertNotIn('mock-token', response.get_data(as_text=True))
        self.assertFalse(self.status()['is_active'])
        self.assertEqual(self.status()['alarm_time'], '22:00')

    def test_early_and_late_jobs_and_short_relative_reservation(self):
        early = self.configure()
        self.assertEqual(self.deliver(early).status_code, 503)
        self.device.assert_not_called()
        self.now += 700
        result = self.deliver(early).json
        self.assertEqual(result['alarm_started_at'], self.now)
        self.assertEqual(result['alarm_deadline_at'], self.now + 300)
        short = self.configure('0.5')
        self.assertEqual(short[2], 1)
        self.assertEqual(short[1]['expected_timestamp'], self.now + 30)

    def test_preserve_stages_and_award_experience_once(self):
        initial, first_penalty = self.initial_challenge()
        version = initial[1]['expected_version']
        self.schedule.reset_mock()
        self.deliver(initial)
        self.schedule.assert_not_called()
        self.device.assert_called_once()

        self.assertTrue(self.answer('initial', version).json['checkin_scheduled'])
        checkin = self.last_job()
        self.assertEqual(checkin[2], 180)
        self.assertEqual(self.deliver(checkin).status_code, 503)
        self.deliver(first_penalty)
        self.line.assert_not_called()
        self.now += 180
        self.deliver(checkin)
        second_penalty = self.last_job()
        self.deliver(checkin)
        self.push.assert_called_once()
        self.now = first_penalty[1]['expected_deadline']
        self.deliver(first_penalty)
        self.line.assert_not_called()
        self.assertEqual(self.answer('initial', version).status_code, 409)
        result = self.answer('checkin', version).json
        self.assertTrue(result['completed'])
        self.assertTrue(result['evolved'])
        self.assertEqual(result['experience_gained'], 10)
        self.assertEqual(self.answer('checkin', version).status_code, 409)
        self.now += 300
        self.deliver(second_penalty)
        self.line.assert_not_called()
        self.assertEqual(self.status()['today_result'], 'success')
        self.assertFalse(self.status()['is_active'])
        self.assertIsNotNone(self.status()['alarm_time'])
        self.assertEqual(self.status()['nidoneeru']['level'], 2)

    def test_stale_checkin_cannot_start_new_checkin(self):
        initial, _ = self.initial_challenge()
        self.answer('initial', initial[1]['expected_version'])
        old_checkin = self.last_job()
        initial, _ = self.initial_challenge()
        self.answer('initial', initial[1]['expected_version'])
        current_checkin = self.last_job()
        self.now += 180
        self.deliver(old_checkin)
        self.push.assert_not_called()
        self.assertEqual(self.status()['alarm_phase'], 'checkin_pending')
        self.deliver(current_checkin)
        self.push.assert_called_once()

    def test_concurrent_checkin_jobs_send_one_push(self):
        initial, _ = self.initial_challenge()
        self.answer('initial', initial[1]['expected_version'])
        checkin = self.last_job()
        self.now += 180
        both_loaded = Barrier(2, timeout=5)
        transition = alarm_cycle._transition

        def race(user, **changes):
            if changes.get('alarm_phase') == 'checkin':
                both_loaded.wait()
            return transition(user, **changes)

        with patch.object(alarm_cycle, '_transition', race), ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(self.deliver, (checkin, checkin)))
        self.assertEqual([response.status_code for response in responses], [200, 200])
        self.push.assert_called_once()
        self.assertEqual(self.status()['alarm_phase'], 'checkin')

    def test_early_answer_and_early_deadline_do_not_advance(self):
        initial = self.configure()
        self.now += initial[2]
        self.deliver(initial)
        version = initial[1]['expected_version']
        penalty = self.last_job()
        self.assertTrue(self.answer('initial', version).json['not_started'])
        self.assertEqual(self.deliver(penalty).status_code, 503)
        self.line.assert_not_called()
        self.now += penalty[2]
        self.assertTrue(self.answer('initial', version).json['expired'])

    def test_penalty_commits_outbox_and_redelivery_does_not_duplicate(self):
        from alarm_app.line_models import LineDestination, UserLineDestination, ShameNotification, LineDelivery
        with app.app_context():
            destination = LineDestination(group_id='fixture-group')
            db.session.add(destination)
            db.session.flush()
            db.session.add(UserLineDestination(user_id=self.user_id, destination_id=destination.id))
            db.session.commit()
        _, penalty = self.initial_challenge()
        self.now = penalty[1]['expected_deadline']
        self.assertEqual(self.deliver(penalty).status_code, 200)
        self.assertEqual(self.deliver(penalty).status_code, 200)
        self.assertEqual(self.status()['today_result'], 'failure')
        self.line.assert_not_called()
        with app.app_context():
            self.assertEqual(AlarmDailyRecord.query.count(), 1)
            self.assertEqual(ShameNotification.query.count(), 1)
            self.assertEqual(LineDelivery.query.count(), 1)
            self.notification_job.assert_called_once_with(ShameNotification.query.one().id)

    def test_recover_failed_deadline_enqueue_without_repeating_device_call(self):
        initial = self.configure()
        self.now += initial[2]
        self.schedule.return_value = False
        self.assertEqual(self.deliver(initial).status_code, 503)
        self.schedule.return_value = True
        self.assertEqual(self.deliver(initial).status_code, 200)
        self.assertEqual(self.last_job()[0], '/webhook/execute_penalty')
        self.device.assert_called_once()

    def test_failed_reservations_do_not_leave_a_live_alarm(self):
        self.schedule.return_value = False
        self.assertEqual(self.client.post('/set', data={'alarm_time': '07:00'}).status_code, 503)
        self.assertFalse(self.status()['is_active'])
        self.assertEqual(self.status()['alarm_time'], '07:00')
        self.schedule.return_value = True
        initial, _ = self.initial_challenge()
        self.schedule.return_value = False
        result = self.answer('initial', initial[1]['expected_version']).json
        self.assertFalse(result['checkin_scheduled'])
        self.assertFalse(self.status()['is_active'])

    def test_legacy_jobs_cannot_start_a_challenge_but_live_challenge_can_finish(self):
        with app.app_context():
            user = db.session.get(User, self.user_id)
            user.is_alarm_active = True
            user.alarm_time = '07:00'
            db.session.commit()
        self.assertTrue(self.status()['needs_reschedule'])
        self.deliver(('/webhook/trigger_alarm', {'user_id': self.user_id}, 0))
        self.device.assert_not_called()
        with app.app_context():
            user = db.session.get(User, self.user_id)
            user.alarm_phase = 'initial'
            user.alarm_started_at = self.now
            user.alarm_deadline_at = self.now + 300
            db.session.commit()
        self.assertFalse(self.status()['needs_reschedule'])
        self.assertTrue(self.answer('initial', None).json['checkin_scheduled'])
        self.assertIsNotNone(self.status()['alarm_schedule_version'])

    def test_existing_database_migrates_without_resetting_alarm_preferences(self):
        with app.app_context():
            user = db.session.get(User, self.user_id)
            user.alarm_time = '07:00'
            user.is_alarm_active = True
            db.session.commit()
            with db.engine.begin() as connection:
                connection.exec_driver_sql('ALTER TABLE user DROP COLUMN alarm_schedule_version')
                connection.exec_driver_sql('ALTER TABLE user DROP COLUMN alarm_penalty_scheduled')
        with patch.object(app_module, '_db_initialized', False):
            status = self.status()
        self.assertEqual(status['alarm_time'], '07:00')
        self.assertTrue(status['needs_reschedule'])

    def test_records_show_cross_year_streak_and_keep_weekday_alignment(self):
        today = date(2027, 1, 2)
        with app.app_context():
            for offset in (*range(9, 15), 1, 2, 3, 4, -1):
                day = today - timedelta(days=offset)
                db.session.add(AlarmDailyRecord(user_id=self.user_id, record_date=day.isoformat(), result='success'))
            db.session.add(AlarmDailyRecord(user_id=self.user_id, record_date='2026-12-28', result='failure'))
            db.session.commit()

        context = {}

        def capture(_sender, **rendered):
            context.update(rendered['context'])

        with patch.object(dashboard, 'datetime') as clock, template_rendered.connected_to(capture, app):
            clock.now.return_value = datetime(2027, 1, 2, 8)
            response = self.client.get('/records')
            self.assertEqual(response.status_code, 200)
            self.assertIn('今日は未確認 · 昨日までの記録', response.get_data(as_text=True))
            streak = context['streak']
            self.assertEqual((streak['current'], streak['longest']), (4, 6))
            self.assertEqual([item['label'] for item in streak['recent_days']], [
                '12/27', '12/28', '12/29', '12/30', '12/31', '1/1', '1/2',
            ])
            self.assertEqual([item['in_streak'] for item in streak['recent_days']],
                             [False, False, True, True, True, True, False])
            self.assertEqual(context['days'][:4], [None] * 4)  # January 1 is Friday.
            self.assertEqual(context['days'][4]['result'], 'success')
            self.assertIsNone(context['days'][6]['result'])  # Future entries are excluded.

            with app.app_context():
                record = AlarmDailyRecord(user_id=self.user_id, record_date=today.isoformat(), result='success')
                db.session.add(record)
                db.session.commit()
            self.client.get('/records')
            self.assertEqual(context['streak']['current'], 5)
            self.assertTrue(context['streak']['recent_days'][-1]['in_streak'])

            with app.app_context():
                record = AlarmDailyRecord.query.filter_by(user_id=self.user_id, record_date=today.isoformat()).one()
                record.result = 'failure'
                db.session.commit()
            self.client.get('/records')
            self.assertEqual(context['streak']['current'], 0)
            self.assertEqual(context['streak']['longest'], 6)
            self.assertEqual(context['streak']['recent_days'][-1]['result'], 'failure')


"""Isolated, mocked LINE group registration and outbox regression tests."""
import hashlib
import os
import unittest
from unittest.mock import Mock, patch


from alarm_app.main import LineAccount, User
from alarm_app.line_models import (LineDestination, UserLineDestination, LineDestinationCode,
                                   ShameNotification, LineDelivery)
from alarm_app.actions import line_notifications as line


class LineDestinationTests(unittest.TestCase):
    setUp = AlarmTimingTests.setUp
    configure = AlarmTimingTests.configure
    last_job = AlarmTimingTests.last_job
    deliver = AlarmTimingTests.deliver
    initial_challenge = AlarmTimingTests.initial_challenge

    def fixture(self):
        account = LineAccount(user_id=self.user_id, line_user_id='U-test')
        dest = LineDestination(group_id='C-test')
        db.session.add_all([account, dest])
        db.session.flush()
        binding = UserLineDestination(user_id=self.user_id, destination_id=dest.id)
        db.session.add(binding)
        db.session.commit()
        return dest, binding

    def event(self, identity='event1', kind='message', timestamp=1000):
        return {'webhookEventId': identity, 'timestamp': timestamp, 'type': kind,
                'source': {'type': 'group', 'groupId': 'C-test', 'userId': 'U-test'},
                'message': {'type': 'text', 'text': '通知先登録 secret'}}

    def code(self):
        db.session.add(LineDestinationCode(user_id=self.user_id,
            digest=hashlib.sha256(b'secret').hexdigest(), expires=line.now() + 600))
        db.session.commit()

    def test_register_requires_matching_sender_and_consumes_once(self):
        with app.app_context(), patch.object(line.requests, 'get', return_value=Mock(status_code=200, json=lambda: {'groupName': '仲間'})):
            dest, binding = self.fixture()
            binding.enabled = False
            self.code()
            wrong = self.event('wrong')
            wrong['source']['userId'] = 'other'
            line.group_event(wrong)
            self.assertFalse(binding.enabled)
            self.assertEqual(LineDestinationCode.query.count(), 1)
            line.group_event(self.event())
            line.group_event(self.event())
            self.assertTrue(binding.enabled)
            self.assertEqual(LineDestinationCode.query.count(), 0)
            self.assertEqual(UserLineDestination.query.count(), 1)
            self.assertEqual(dest.name, '仲間')

    def test_leave_cancels_and_rejoin_does_not_restore(self):
        with app.app_context():
            dest, binding = self.fixture()
            line.enqueue_failure(db.session.get(User, self.user_id), 'failure')
            db.session.commit()
            line.group_event(self.event('leave', 'leave', 2000))
            self.assertFalse(binding.enabled)
            self.assertEqual(LineDelivery.query.one().state, 'cancelled')
            line.group_event(self.event('oldjoin', 'join', 1000))
            self.assertFalse(dest.active)
            line.group_event(self.event('newjoin', 'join', 3000))
            self.assertTrue(dest.active)
            self.assertFalse(binding.enabled)

    def test_no_destination_means_no_outbox(self):
        with app.app_context():
            line.enqueue_failure(db.session.get(User, self.user_id), 'failure')
            db.session.commit()
            self.assertEqual(ShameNotification.query.count(), 0)

    def test_delivery_retry_reuses_body_and_key(self):
        with app.app_context(), patch.dict(os.environ, LINE_CHANNEL_ACCESS_TOKEN='test'), \
                patch('alarm_app.services.generate_shame_text', return_value='本文') as generate, \
                patch.object(line.requests, 'get', return_value=Mock(status_code=200)), \
                patch.object(line.requests, 'post', side_effect=[line.requests.Timeout(), Mock(status_code=200)]) as post:
            self.fixture()
            line.enqueue_failure(db.session.get(User, self.user_id), 'failure')
            db.session.commit()
            notification = ShameNotification.query.one()
            line.process_notification(notification.id)
            delivery = LineDelivery.query.one()
            self.assertEqual(delivery.state, 'pending')
            self.notification_job.assert_called_once()
            retry_id, delay = self.notification_job.call_args.args
            self.assertEqual(retry_id, notification.id)
            self.assertGreater(delay, 0)
            self.notification_job.reset_mock()
            delivery.due = 0
            db.session.commit()
            line.process_notification(notification.id)
            self.assertEqual(delivery.state, 'accepted')
            self.notification_job.assert_not_called()
            generate.assert_called_once()
            self.assertEqual(post.call_args_list[0].kwargs['headers']['X-Line-Retry-Key'],
                             post.call_args_list[1].kwargs['headers']['X-Line-Retry-Key'])
            self.assertEqual(post.call_args.kwargs['json']['to'], 'C-test')
            line.process_notification(notification.id)
            self.assertEqual(post.call_count, 2)

    def test_worker_auth_and_csrf(self):
        with patch.dict(os.environ, LINE_WORKER_TOKEN='worker-test', QSTASH_CURRENT_SIGNING_KEY='x' * 32, APP_BASE_URL='https://example.test'):
            self.assertEqual(self.client.post('/webhook/line-deliveries').status_code, 401)
            import jwt, base64, hashlib, time
            signature = jwt.encode({'iss': 'Upstash', 'sub': 'https://example.test/webhook/line-deliveries',
                'exp': int(time.time()) + 60, 'nbf': int(time.time()) - 1,
                'body': base64.urlsafe_b64encode(hashlib.sha256(b'').digest()).decode().rstrip('=')}, 'x' * 32, algorithm='HS256')
            self.assertEqual(self.client.post('/webhook/line-deliveries', headers={'Authorization': 'Bearer worker-test'}).status_code, 401)
            self.assertEqual(self.client.post('/webhook/line-deliveries', headers={'Authorization': 'Bearer worker-test', 'Upstash-Signature': signature}).status_code, 200)
        self.assertEqual(self.client.post('/line/destinations/code').status_code, 400)
        self.assertEqual(self.client.post('/groups/create').status_code, 410)
        self.assertEqual(self.client.post('/generate_shame').status_code, 410)
        self.assertEqual(self.client.get('/groups').status_code, 200)
    def test_expired_code_and_old_leave_do_not_change_binding(self):
        with app.app_context(), patch.object(line.requests, 'get', return_value=Mock(status_code=200, json=lambda: {})):
            dest, binding = self.fixture()
            binding.enabled = False
            self.code()
            code = LineDestinationCode.query.one()
            code.expires = 0
            db.session.commit()
            line.group_event(self.event('expired'))
            self.assertFalse(binding.enabled)
            code.expires = line.now() + 600
            db.session.commit()
            line.group_event(self.event('valid', timestamp=3000))
            line.group_event(self.event('late-leave', 'leave', 2000))
            self.assertTrue(binding.enabled)
            self.assertTrue(dest.active)

    def test_member_exit_and_unlink_cancel_pending_deliveries(self):
        with app.app_context():
            dest, binding = self.fixture()
            line.enqueue_failure(db.session.get(User, self.user_id), 'failure')
            db.session.commit()
            event = self.event('member-left', 'memberLeft')
            event['left'] = {'members': [{'userId': 'U-test'}]}
            line.group_event(event)
            self.assertFalse(binding.enabled)
            self.assertEqual(LineDelivery.query.one().state, 'cancelled')
            self.assertTrue(dest.active)

    def test_retry_budget_and_revoked_destination_prevent_post(self):
        with app.app_context(), patch('alarm_app.services.generate_shame_text', return_value='本文'), \
                patch.object(line.requests, 'post') as post:
            dest, binding = self.fixture()
            line.enqueue_failure(db.session.get(User, self.user_id), 'failure')
            db.session.commit()
            delivery = LineDelivery.query.one()
            delivery.created = line.now() - 3601
            db.session.commit()
            line.process_notification(delivery.notification_id)
            self.assertEqual(delivery.state, 'failed')
            post.assert_not_called()

    def test_schema_creation_is_repeatable_and_preserves_account(self):
        with app.app_context():
            self.fixture()
            db.create_all()
            db.create_all()
            self.assertEqual(LineAccount.query.count(), 1)
            self.assertEqual(UserLineDestination.query.count(), 1)

    def test_event_publish_forwards_auth_and_notification_id(self):
        from alarm_app import services
        with patch.dict(os.environ, QSTASH_TOKEN='qstash-test', LINE_WORKER_TOKEN='worker-test',
                        APP_BASE_URL='https://example.test', QSTASH_URL='https://qstash.test'), \
                patch.object(services.requests, 'post', return_value=Mock(status_code=202)) as post:
            self.assertTrue(services.schedule_qstash('/webhook/line-deliveries', None, 0,
                                                    job_payload={'notification_id': 42}))
            self.assertEqual(post.call_args.args[0],
                             'https://qstash.test/v2/publish/https://example.test/webhook/line-deliveries')
            self.assertEqual(post.call_args.kwargs['json'], {'notification_id': 42})
            headers = post.call_args.kwargs['headers']
            self.assertEqual(headers['Authorization'], 'Bearer qstash-test')
            self.assertEqual(headers['Upstash-Forward-Authorization'], 'Bearer worker-test')
            self.assertEqual(headers['Upstash-Delay'], '0s')

    def test_targeted_worker_only_processes_requested_notification(self):
        with patch.object(line, 'worker_authorized', return_value=True), \
                patch.object(line, 'process_notification') as process:
            self.assertEqual(self.client.post('/webhook/line-deliveries', json={'notification_id': 42}).status_code, 200)
            process.assert_called_once_with(42)
            process.reset_mock()
            for invalid in (True, 0, -1, '42', None, 2**63):
                self.assertEqual(self.client.post('/webhook/line-deliveries', json={'notification_id': invalid}).status_code, 400)
            process.assert_not_called()

    def test_failed_initial_publish_is_recovered_from_committed_outbox(self):
        with app.app_context():
            self.fixture()
        _, penalty = self.initial_challenge()
        self.now = penalty[1]['expected_deadline']

        def failed_publish(notification_id):
            # Another DB connection must see both the failure and its outbox before publish.
            with db.engine.connect() as connection:
                self.assertEqual(connection.exec_driver_sql('SELECT COUNT(*) FROM line_delivery').scalar(), 1)
                self.assertEqual(connection.exec_driver_sql('SELECT COUNT(*) FROM alarm_daily_record').scalar(), 1)
            return False

        self.notification_job.side_effect = failed_publish
        self.assertEqual(self.deliver(penalty).status_code, 200)
        self.assertEqual(self.deliver(penalty).status_code, 200)
        self.notification_job.assert_called_once()
        with app.app_context():
            notification_id = ShameNotification.query.one().id
            self.assertEqual(LineDelivery.query.one().state, 'pending')
        with patch.object(line, 'worker_authorized', return_value=True), \
                patch.object(line, 'process_notification') as process:
            self.assertEqual(self.client.post('/webhook/line-deliveries', json={}).status_code, 200)
            process.assert_called_once_with(notification_id)

    def test_immediate_and_recovery_duplicate_jobs_do_not_resend(self):
        with app.app_context(), patch.dict(os.environ, LINE_CHANNEL_ACCESS_TOKEN='test'), \
                patch('alarm_app.services.generate_shame_text', return_value='本文'), \
                patch.object(line.requests, 'get', return_value=Mock(status_code=200)), \
                patch.object(line.requests, 'post', return_value=Mock(status_code=200)) as post:
            self.fixture()
            notification_id = line.enqueue_failure(db.session.get(User, self.user_id), 'failure')
            db.session.commit()
            line.process_notification(notification_id)
            line.process_notification(notification_id)
            self.assertEqual(LineDelivery.query.one().state, 'accepted')
            post.assert_called_once()
            self.notification_job.assert_not_called()


class LineRecoveryTests(unittest.TestCase):
    setUp = AlarmTimingTests.setUp
    path = '/login/recovery'

    def test_signup_enforces_recovery_password_limits(self):
        browser = app.test_client()
        self.assertIn('minlength="8" maxlength="128"', browser.get('/signup').get_data(as_text=True))
        self.assertNotIn('minlength=', browser.get('/login').get_data(as_text=True))
        for length in (7, 8, 128, 129):
            with self.subTest(length=length):
                username = f'length-{length}'
                response = browser.post('/signup', data={'username': username, 'password': 'a' * length})
                accepted = 8 <= length <= 128
                self.assertEqual(response.location, '/login' if accepted else '/signup')
                with app.app_context():
                    self.assertEqual(User.query.filter_by(username=username).count(), int(accepted))

    def setup_account(self):
        from werkzeug.security import generate_password_hash
        with app.app_context():
            user = db.session.get(User, self.user_id)
            user.password = generate_password_hash('old-password', method='pbkdf2:sha256')
            db.session.add(LineAccount(user_id=user.id, line_user_id='U-example', link_code='pending-link'))
            db.session.add(AlarmDailyRecord(user_id=user.id, record_date='2026-11-22', result='success'))
            db.session.commit()

    def start(self, browser):
        import re
        browser.get(self.path)
        response = self.submit(browser, 'start')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        return re.search(r'復旧 ([\w-]+)</code>', response.get_data(as_text=True))[1]

    def submit(self, browser, action, **fields):
        with browser.session_transaction() as session:
            csrf = session['recovery_csrf']
        return browser.post(self.path, data={'action': action, 'csrf': csrf, **fields})

    def webhook(self, code, *, source='user', sender='U-example', signed=True):
        import base64
        import hmac
        import json
        payload = json.dumps({'events': [{'type': 'message', 'replyToken': 'example',
            'source': {'type': source, 'userId': sender},
            'message': {'type': 'text', 'text': f'復旧 {code}'}}]}).encode()
        signature = base64.b64encode(hmac.digest(b'test-secret', payload, 'sha256')).decode()
        with patch.dict(os.environ, LINE_CHANNEL_SECRET='test-secret'), \
                patch('alarm_app.actions.recovery.send_line_reply') as reply:
            response = app.test_client().post('/webhook/line', data=payload, content_type='application/json',
                                              headers={'X-Line-Signature': signature if signed else 'invalid'})
        text = reply.call_args.args[1] if reply.called else ''
        confirmation = text.splitlines()[0].split(': ', 1)[1] if text.startswith('確認コード: ') else None
        return response.status_code, confirmation

    def verify(self, browser):
        code = self.start(browser)
        status, confirmation = self.webhook(code)
        self.assertEqual(status, 200)
        self.assertIsNotNone(confirmation)
        self.submit(browser, 'confirm', confirmation=confirmation)
        self.assertIn('<strong>fixture</strong>', browser.get(self.path).get_data(as_text=True))

    def test_recovery_preserves_account_and_revokes_session_and_remember_cookie(self):
        self.setup_account()
        old = app.test_client()
        self.assertEqual(old.post('/login', data={'username': 'fixture', 'password': 'old-password'}).status_code, 302)
        self.assertIsNotNone(old.get_cookie('remember_token'))
        old.delete_cookie(app.config['SESSION_COOKIE_NAME'])
        self.assertEqual(old.get('/settings').status_code, 200)
        old.delete_cookie(app.config['SESSION_COOKIE_NAME'])
        browser = app.test_client()
        self.verify(browser)
        response = self.submit(browser, 'reset', password='new-password', password_confirmation='new-password')
        self.assertTrue(response.location.endswith('/login'))
        self.assertIn('class="auth-message status-good"', browser.get('/login').get_data(as_text=True))
        self.assertEqual(old.get('/settings').status_code, 302)
        self.assertEqual(self.client.get('/settings').status_code, 302)
        self.assertEqual(browser.post('/login', data={'username': 'fixture', 'password': 'old-password'}).status_code, 200)
        self.assertEqual(browser.post('/login', data={'username': 'fixture', 'password': 'new-password'}).status_code, 302)
        self.assertEqual(browser.get('/settings').status_code, 200)
        with app.app_context():
            self.assertEqual(AlarmDailyRecord.query.count(), 1)
            self.assertEqual(LineAccount.query.one().line_user_id, 'U-example')
            self.assertIsNone(LineAccount.query.one().link_code)

    def test_codes_are_bound_to_browser_and_only_signed_private_chat_can_answer(self):
        self.setup_account()
        browser, other = app.test_client(), app.test_client()
        code = self.start(browser)
        self.start(other)
        self.assertEqual(self.webhook(code, signed=False), (401, None))
        self.assertEqual(self.webhook(code, source='group'), (200, None))
        self.assertEqual(self.webhook(code, sender='U-unlinked'), (200, None))
        status, confirmation = self.webhook(code)
        self.assertEqual(status, 200)
        self.assertIsNotNone(confirmation)
        self.assertEqual(self.webhook(code), (200, None))
        self.assertEqual(browser.post(self.path, data={'action': 'confirm', 'confirmation': confirmation}).status_code, 400)
        self.submit(other, 'confirm', confirmation=confirmation)
        self.assertNotIn('<strong>fixture</strong>', other.get(self.path).get_data(as_text=True))
        self.assertNotIn('<strong>fixture</strong>', browser.get(self.path).get_data(as_text=True))
        self.submit(browser, 'confirm', confirmation=confirmation)
        self.assertIn('<strong>fixture</strong>', browser.get(self.path).get_data(as_text=True))

    def test_expiration_attempt_limit_and_reissue(self):
        from alarm_app.actions import recovery
        self.setup_account()
        browser = app.test_client()
        code = self.start(browser)
        with patch.object(recovery.time, 'time', return_value=recovery.time.time() + 601):
            self.assertEqual(self.webhook(code), (200, None))
        replacement = self.start(browser)
        self.assertEqual(self.webhook(code), (200, None))
        _, confirmation = self.webhook(replacement)
        self.assertIsNotNone(confirmation)
        for _ in range(recovery.MAX_ATTEMPTS):
            self.submit(browser, 'confirm', confirmation='wrong')
        self.submit(browser, 'confirm', confirmation=confirmation)
        self.assertNotIn('<strong>fixture</strong>', browser.get(self.path).get_data(as_text=True))

    def test_line_change_blocks_password_reset(self):
        self.setup_account()
        browser = app.test_client()
        self.verify(browser)
        with app.app_context():
            LineAccount.query.one().line_user_id = 'U-different'
            db.session.commit()
        self.submit(browser, 'reset', password='new-password', password_confirmation='new-password')
        with app.app_context():
            self.assertEqual(db.session.get(User, self.user_id).auth_version, 0)

    def test_concurrent_resets_commit_once(self):
        self.setup_account()
        browser = app.test_client()
        self.verify(browser)
        cookie = browser.get_cookie(app.config['SESSION_COOKIE_NAME'])
        barrier = Barrier(2)

        def reset():
            client = app.test_client()
            client.set_cookie(cookie.key, cookie.value)
            barrier.wait(timeout=5)
            return self.submit(client, 'reset', password='new-password', password_confirmation='new-password').location

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: reset(), range(2)))
        self.assertEqual(results.count('/login'), 1)
        with app.app_context():
            self.assertEqual(db.session.get(User, self.user_id).auth_version, 1)

    def test_legacy_schema_migration_preserves_existing_login(self):
        self.setup_account()
        with app.app_context(), db.engine.begin() as connection:
            connection.exec_driver_sql('ALTER TABLE user DROP COLUMN auth_version')
            connection.exec_driver_sql('DROP TABLE line_recovery')
        with patch.object(app_module, '_db_initialized', False):
            self.assertEqual(self.client.get('/settings').status_code, 200)
        with app.app_context():
            self.assertEqual(db.session.get(User, self.user_id).auth_version, 0)
            self.assertEqual(LineAccount.query.one().line_user_id, 'U-example')
        self.start(app.test_client())

    def test_browser_errors_use_shared_layout_without_changing_webhook_errors(self):
        browser = app.test_client()
        for response, status, text in (
            (browser.get('/missing-page'), 404, 'ページが見つかりません'),
            (browser.post(self.path), 400, '復旧画面へ戻る'),
        ):
            self.assertEqual(response.status_code, status)
            html = response.get_data(as_text=True)
            self.assertIn('lang="ja"', html)
            self.assertIn('dashboard.css', html)
            self.assertIn(text, html)
        for _ in range(5):
            self.start(browser)
        limited = self.submit(browser, 'start')
        self.assertEqual(limited.status_code, 429)
        self.assertIn('操作の回数が上限に達しました', limited.get_data(as_text=True))
        with patch.dict(os.environ, LINE_WORKER_TOKEN='worker-test'):
            denied = browser.post('/webhook/line-deliveries')
        self.assertEqual(denied.status_code, 401)
        self.assertNotIn(b'dashboard.css', denied.data)


if __name__ == '__main__':
    unittest.main()
