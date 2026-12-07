"""Standalone tools and web/cron must resolve the same classifier settings."""
import os
import sqlite3
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import article_filter
from tools import topic_classifier


class TestSettings(unittest.TestCase):
    def test_dotenv_settings_apply_without_importing_web_application(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'tools').mkdir()
            (root/'.env').write_text('export GEMINI_API_KEY="fake-root-key"\nGEMINI_FREE_ACCESS_VERIFIED=1\nGEMINI_RPM=100\nGEMINI_TPM=20000\nCLASSIFIER_DIR='+directory+'/classifier\n')
            (root/'tools/.env.local').write_text('GEMINI_API_KEY=fake-fallback-key\nGEMINI_GROUP_SIZE=5\n')
            with patch.dict(os.environ, {}, clear=True), patch.object(topic_classifier, 'BASE_DIR', root):
                cfg = article_filter.runtime_config()
                self.assertTrue(cfg.free_access_verified)
                self.assertEqual(cfg.api_key, 'fake-root-key')
                self.assertEqual(cfg.rpm, 100)
                self.assertEqual(cfg.tpm, 20000)
                self.assertEqual(cfg.group_size, 5)
                self.assertEqual(cfg.cache_path, root/'classifier/cache.db')
            with patch.dict(os.environ, {'GEMINI_FREE_ACCESS_VERIFIED':'0', 'GEMINI_RPM':'70'}, clear=True), patch.object(topic_classifier, 'BASE_DIR', root):
                cfg = article_filter.runtime_config()
                self.assertFalse(cfg.free_access_verified)
                self.assertEqual(cfg.rpm, 70)

    def test_source_release_fixes_are_bounded_and_idempotent(self):
        conn = sqlite3.connect(':memory:')
        try:
            conn.execute('CREATE TABLE newsletter_sources(name TEXT,url TEXT,status TEXT)')
            conn.executemany('INSERT INTO newsletter_sources VALUES (?,?,?)', [
                ('9to5Google','https://9to5google.com/','active'),
                ('ActiveTest','https://active.example/feed','active'),
                ('Other','https://active.example/feed','active')])
            sql = (Path(__file__).parent/'classifier_source_fixes.sql').read_text()
            conn.commit()
            conn.executescript(sql); conn.executescript(sql)
            rows = {name:(url,status) for name,url,status in conn.execute('SELECT * FROM newsletter_sources')}
            self.assertEqual(rows['9to5Google'],('https://9to5google.com/feed/','active'))
            self.assertEqual(rows['ActiveTest'][1],'disabled')
            self.assertEqual(rows['Other'][1],'active')
            conn.execute("UPDATE newsletter_sources SET url='https://custom.test/rss' WHERE name='9to5Google'")
            conn.commit();conn.executescript(sql)
            self.assertEqual(conn.execute("SELECT url FROM newsletter_sources WHERE name='9to5Google'").fetchone()[0], 'https://custom.test/rss')
        finally:
            conn.close()

    def test_accuracy_gate_cannot_pass_when_shuffled_run_is_incomplete(self):
        import copy
        from tools.evaluate_classifier import assess
        holdout={'tech':50,'non_tech':35,'ambiguous':15,'tech_false_rejections':0,
                 'non_tech_rejection_rate':.95,'ambiguous_rejections':0,'unavailable':0}
        report={'metrics':{'all':{'unavailable':0},'holdout':holdout},'token_usage_complete':True}
        report['shuffled']=copy.deepcopy(report)
        reports={n:copy.deepcopy(report) for n in (1,5,10)}
        self.assertTrue(assess(reports,1)['evaluation_passed'])
        reports[1]['shuffled']['metrics']['all']['unavailable']=1
        self.assertFalse(assess(reports,1)['evaluation_passed'])
        reports[1]['shuffled']['metrics']['all']['unavailable']=0
        reports[1]['shuffled']['metrics']['holdout']['non_tech_rejection_rate']=.89
        self.assertFalse(assess(reports,1)['evaluation_passed'])


if __name__ == '__main__':
    unittest.main()
