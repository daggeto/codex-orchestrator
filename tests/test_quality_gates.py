"""Validation, retry, scope and merge gates that keep tasks from failing on problems they did not cause."""
from __future__ import annotations

import copy
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from orchestrator.merges import MergeService
from orchestrator.protocol.envelope import EnvelopeError, parse_envelope
from orchestrator.workflows import baseline
from orchestrator.workflows.decisions import ACCEPT, EXPAND, SPLIT, scope_note
from orchestrator.workflows.feature_graph import FEATURE_GRAPH


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class BaselineTests(unittest.TestCase):
    def test_only_failures_missing_on_the_base_commit_block(self):
        failures = [{'command': 'pytest', 'fingerprint': 'old', 'reason': 'x'},
                    {'command': 'pytest', 'fingerprint': 'new', 'reason': 'y'},
                    {'command': 'pytest', 'fingerprint': 'unclear', 'reason': 'z'}]
        known = {'old': {'status': baseline.PRE_EXISTING, 'evidence': 'fails on base'},
                 'new': {'status': baseline.INTRODUCED, 'evidence': 'passes on base'},
                 'unclear': {'status': baseline.UNKNOWN, 'evidence': 'could not run'}}
        new, old = baseline.split_failures(failures, known)
        self.assertEqual(['new', 'unclear'], [c['fingerprint'] for c in new])
        self.assertEqual(['old'], [c['fingerprint'] for c in old])

    def test_baseline_report_defaults_unreported_failures_to_unknown(self):
        text = '{"baseline_commit": "abc", "results": [{"fingerprint": "a", "status": "fails_on_base", "evidence": "same"}]}'
        result = baseline.baseline_report(text, 'abc', ['a', 'b'])
        self.assertEqual(baseline.PRE_EXISTING, result['a']['status'])
        self.assertEqual(baseline.UNKNOWN, result['b']['status'])
        with self.assertRaises(ValueError):
            baseline.baseline_report(text, 'other', ['a'])

    def test_stored_feature_graph_adopts_the_comparison_once(self):
        stored = copy.deepcopy(FEATURE_GRAPH)
        checks = next(n for n in stored['nodes'] if n['id'] == 'checks')
        self.assertIn('pre_existing', checks['outputs'])
        self.assertFalse(baseline.adopt('feature', stored))
        checks['instructions'] = checks['instructions'].replace(baseline.CHECKS_BASELINE, '')
        checks['outputs'] = ['commands', 'not_run']
        self.assertTrue(baseline.adopt('feature', stored))
        self.assertIn('new_failures', checks['outputs'])


class FindingAnalysisTests(unittest.TestCase):
    def block(self, finding, status='changes_requested'):
        import json
        return ('```orchestrator-result\n' + json.dumps({'status': status, 'summary': 'Review.', 'findings': [finding]}) + '\n```')

    def test_blocking_findings_need_cause_origin_and_fix(self):
        allowed = ['approved', 'changes_requested']
        with self.assertRaises(EnvelopeError):
            parse_envelope(self.block({'severity': 'major', 'text': 'Broken'}), allowed_statuses=allowed)
        envelope = parse_envelope(self.block({'severity': 'major', 'text': 'Broken', 'file': 'a.py', 'line': 3,
                                              'cause': 'Off by one.', 'origin': 'Pre-existing', 'fix': 'Use <=.'}),
                                  allowed_statuses=allowed)
        self.assertEqual('pre-existing', envelope.findings[0].origin)
        self.assertEqual(3, envelope.findings[0].line)
        # Notes and approvals stay free-form.
        parse_envelope(self.block({'severity': 'note', 'text': 'Nit'}), allowed_statuses=allowed)
        parse_envelope(self.block({'severity': 'major', 'text': 'Later'}, 'approved'), allowed_statuses=allowed)


class ScopeNoteTests(unittest.TestCase):
    def test_each_choice_tells_the_implementer_what_to_do(self):
        note = scope_note({'scope_decisions': [
            {'choice': EXPAND, 'note': ''}, {'choice': SPLIT, 'task_id': 't2'}, {'choice': ACCEPT, 'note': 'Skip the migration.'}]})
        self.assertIn('approved expanding', note)
        self.assertIn('separate task (t2)', note)
        self.assertIn('keep the current scope', note)
        self.assertIn('Skip the migration.', note)
        self.assertEqual('', scope_note({}))


class GitStateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        git(self.repo, '-c', 'user.email=t@example.com', '-c', 'user.name=T', 'commit', '-q', '--allow-empty', '-m', 'a')
        self.service = MergeService(SimpleNamespace(store=None))

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_stale_auto_merge_is_named_and_cleanable(self):
        head = git(self.repo, 'rev-parse', 'HEAD')
        (self.repo / '.git' / 'AUTO_MERGE').write_text(head + '\n')
        items = await self.service.git_state(str(self.repo))
        self.assertEqual(['AUTO_MERGE'], [i['code'] for i in items])
        self.assertTrue(items[0]['cleanup'])
        self.assertIn('No merge is running', items[0]['message'])

    async def test_running_merge_is_not_offered_cleanup(self):
        head = git(self.repo, 'rev-parse', 'HEAD')
        for name in ('MERGE_HEAD', 'AUTO_MERGE'):
            (self.repo / '.git' / name).write_text(head + '\n')
        items = await self.service.git_state(str(self.repo))
        self.assertEqual(['MERGE_HEAD'], [i['code'] for i in items])
        self.assertFalse(items[0]['cleanup'])
        self.assertIn('git merge --abort', items[0]['action'])


if __name__ == '__main__':
    unittest.main()
