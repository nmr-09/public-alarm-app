"""Check the rendering and asset boundaries of mascot evolution."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('growth', ROOT / 'alarm_app/nidoneeru.py')
growth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(growth)


class EvolutionTests(unittest.TestCase):
    def test_home_and_records_templates_render_all_evolutions(self):
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        env = Environment(loader=FileSystemLoader(ROOT / 'templates'),
                          autoescape=select_autoescape())
        env.globals['url_for'] = lambda endpoint, **kw: '/static/' + kw['filename'] if endpoint == 'static' else '/' + endpoint
        user = SimpleNamespace(username='Test', alarm_time=None, is_alarm_active=False,
                               bedtime_time=None, is_bedtime_active=False, grace_period=3,
                               send_line_enabled=False)
        for level in (1, 2, 4, 8):
            state = SimpleNamespace(level=level, experience=90)
            result = growth.describe_growth(state)
            home = env.get_template('index.html').render(user=user, growth=result, today_result=None)
            records = env.get_template('records.html').render(
                user=user, growth=result, days=[], month_label='2026年11月',
                streak=dict(current=0, longest=0, today_result=None, recent_days=[]))
            self.assertIn(result['image'], home)
            self.assertIn('id="growth-result"', home)
            self.assertNotIn('今月の起床記録', home)
            self.assertIn(result['image'], records)
            self.assertIn('<progress max="100" value="90"', records)

    def test_boundaries_and_asset_existence(self):
        for level, stage in [(1, 1), (2, 2), (3, 2), (4, 3), (7, 3), (8, 4), (100, 4)]:
            result = growth.describe_growth(SimpleNamespace(level=level, experience=90))
            self.assertEqual(result['stage'], stage)
            self.assertTrue((ROOT / result['image'].lstrip('/')).exists())
        self.assertEqual(growth.describe_growth(None)['level'], 1)
        self.assertIsNone(result['next_evolution_level'])
