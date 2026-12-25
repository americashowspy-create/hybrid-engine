"""Real Semgrep reports must import unmodified; hostile variants must still fail closed.

The fixtures under tests/fixtures/evidence/semgrep-1.190.0 are byte-for-byte Semgrep
1.190.0 output produced offline from synthetic sample files (see the README beside
them). Nothing here runs a scanner, opens the network or reads a real project.
"""
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from hybrid_engine.advisor import advise
from hybrid_engine.cli import main
from hybrid_engine.evidence_bridge import evidence_markdown, import_evidence

FIXTURES = Path(__file__).parent / 'fixtures' / 'evidence' / 'semgrep-1.190.0'
FINDINGS = FIXTURES / 'findings.sarif'
NO_FINDINGS = FIXTURES / 'no-findings.sarif'
LONG_RULE = ('rules.demo-long-rule-identifier-kept-over-one-hundred-characters-'
             'to-match-the-doubled-names-used-by-public-rule-registries')
NO_SUPPRESSIONS = {'results': 0, 'finding_ids': [], 'handling': 'NOT_ACCEPTED'}


def real_report():
    return json.loads(FINDINGS.read_text(encoding='utf-8'))


def one_result(document):
    """Keep only the first result, so a mutation is the only thing under test."""
    document['runs'][0]['results'] = document['runs'][0]['results'][:1]
    return document['runs'][0]['results'][0]


def import_document(document, **kwargs):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / 'report.sarif'
        path.write_text(json.dumps(document), encoding='utf-8')
        return import_evidence([path], **kwargs)


def native(**tool):
    return {'schema_version': 1, 'kind': 'external_evidence',
            'tool': {'name': 'fixture-scanner', 'version': '1.0', **tool},
            'target': {'code_sha': 'a' * 40, 'environment': 'fixture', 'scope': ['src/app.ts']},
            'coverage': {'status': 'COMPLETE'},
            'findings': [{'rule': 'fixture/rule', 'path': 'src/app.ts', 'line': 4, 'severity': 'medium'}]}


class RealSemgrepReportTests(unittest.TestCase):
    def test_fixtures_are_the_recorded_tool_output(self):
        digests = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (FINDINGS, NO_FINDINGS)}
        readme = (FIXTURES / 'README.md').read_text(encoding='utf-8')
        for name, digest in digests.items():
            with self.subTest(name=name):
                self.assertIn(f'`{name}`: `{digest}`', readme)

    def test_unmodified_report_is_imported_as_unverified_claims(self):
        report = import_evidence([FINDINGS])
        self.assertEqual(len(report['findings']), 6)
        # A real report declares no Hybrid scope, so coverage is never inferred complete.
        self.assertEqual(report['status'], 'INCOMPLETE')
        self.assertEqual(report['coverage']['status'], 'INCOMPLETE')
        for finding in report['findings']:
            with self.subTest(path=finding['path'], line=finding['line']):
                self.assertEqual(finding['confidence'], 'suspected')
                self.assertEqual(finding['verification_status'], 'NEEDS_VALIDATION')
                self.assertEqual(finding['source'], 'evidence_bridge')
                claim, = finding['provenance']
                self.assertEqual(claim['tool'], 'Semgrep-OSS')
                self.assertEqual(claim['version'], '1.190.0')
                self.assertEqual(claim['claimed_verification'], 'NEEDS_VALIDATION')
                self.assertEqual(claim['environment'], 'unknown')
                self.assertIsNone(claim['claimed_code_sha'])
                self.assertEqual(claim['sha_match'], 'NOT_VERIFIED')

    def test_severity_comes_from_the_rule_when_the_result_has_no_level(self):
        document = real_report()
        self.assertTrue(all('level' not in result for result in document['runs'][0]['results']))
        report = import_evidence([FINDINGS])
        severities = {(f['path'], f['line']): f['severity'] for f in report['findings']}
        self.assertEqual(severities, {
            ('src/app.py', 5): 'medium',              # WARNING rule
            ('src/app.py', 6): 'high',                # ERROR rule
            ('src/app.py', 7): 'low',                 # INFO rule
            ('src/long_rule.py', 5): 'medium',
            ('src/silenced.py', 5): 'medium',
            ('src/sub dir/my file.py', 5): 'medium',
        })

    def test_long_rule_identifiers_and_paths_with_spaces_are_preserved(self):
        self.assertGreater(len(LONG_RULE), 100)
        report = import_evidence([FINDINGS])
        rules = {f['path']: f['provenance'][0]['external_rule'] for f in report['findings']}
        self.assertEqual(rules['src/long_rule.py'], LONG_RULE)
        self.assertEqual(rules['src/sub dir/my file.py'], 'rules.demo-marker-warning')

    def test_result_silenced_in_source_is_imported_and_listed_not_accepted(self):
        report = import_evidence([FINDINGS])
        silenced, = [f for f in report['findings'] if f['path'] == 'src/silenced.py']
        self.assertEqual(silenced['verification_status'], 'NEEDS_VALIDATION')
        self.assertEqual(silenced['provenance'][0]['claimed_verification'], 'NEEDS_VALIDATION')
        self.assertEqual(report['evidence_bridge']['sarif_suppressions'],
                         {'results': 1, 'finding_ids': [silenced['id']], 'handling': 'NOT_ACCEPTED'})
        rendered = evidence_markdown(report)
        self.assertIn('## Suppressed in the source report (not accepted)', rendered)
        self.assertIn(silenced['id'], rendered.split('## Suppressed in the source report (not accepted)')[1])
        self.assertTrue(any('suppress' in limitation.lower() for limitation in report['limitations']))

    def test_untrusted_text_of_the_real_report_is_omitted_everywhere(self):
        report = import_evidence([FINDINGS])
        for rendered in (json.dumps(report), evidence_markdown(report), json.dumps(advise(report))):
            for text in ('Synthetic marker call', 'marker_warning(value)', 'nosemgrep',
                         'requires login', 'Semgrep Finding', 'very-high', 'sarif-schema'):
                with self.subTest(text=text):
                    self.assertNotIn(text, rendered)

    def test_advisor_reads_the_import_and_keeps_every_order_blocked(self):
        report = import_evidence([FINDINGS])
        work = advise(report)
        self.assertEqual(work['status'], 'BLOCKED')
        self.assertEqual(len(work['work_orders']), 6)
        self.assertTrue(all(order['status'] == 'BLOCKED' for order in work['work_orders']))
        self.assertIn(LONG_RULE, {order['evidence']['provenance'][0]['external_rule'] for order in work['work_orders']})
        self.assertEqual({order['priority'] for order in work['work_orders']}, {'P1_REVIEW', 'P2_REVIEW', 'P3_REVIEW'})

    def test_report_without_findings_does_not_certify_security(self):
        report = import_evidence([NO_FINDINGS])
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['status'], 'INCOMPLETE')
        self.assertEqual(report['evidence_bridge']['sarif_suppressions'], NO_SUPPRESSIONS)
        self.assertNotIn('Suppressed in the source report', evidence_markdown(report))
        self.assertEqual(advise(report)['status'], 'BLOCKED')

    def test_import_is_deterministic_and_order_independent(self):
        first = import_evidence([FINDINGS, NO_FINDINGS])
        self.assertEqual(first, import_evidence([NO_FINDINGS, FINDINGS]))
        self.assertEqual(first['findings'], import_evidence([FINDINGS])['findings'])

    def test_cli_imports_the_real_report_offline_and_leaves_it_untouched(self):
        before = FINDINGS.read_bytes()
        with patch('socket.socket', side_effect=AssertionError('No network')):
            for fmt in ('json', 'markdown'):
                out = io.StringIO()
                with self.subTest(format=fmt), contextlib.redirect_stdout(out):
                    self.assertEqual(main(['evidence-import', '--report', str(FINDINGS), '--format', fmt]), 0)
                if fmt == 'json':
                    self.assertEqual(len(json.loads(out.getvalue())['findings']), 6)
                else:
                    self.assertIn('- Ferramenta: `Semgrep-OSS` 1.190.0', out.getvalue())
                    self.assertIn('regra `rules.demo-marker-error` (`Semgrep-OSS`)', out.getvalue())
        self.assertEqual(before, FINDINGS.read_bytes())


class SarifBoundaryTests(unittest.TestCase):
    """Accepting real tool output must not relax what a hostile report can do."""

    def location(self, document):
        return one_result(document)['locations'][0]['physicalLocation']['artifactLocation']

    def test_only_the_source_root_base_is_accepted(self):
        for base in ('ROOT', 'SRCROOT', '%srcroot%', '%SRCROOT% ', 'file:///', '', None, 5, ['%SRCROOT%']):
            document = real_report()
            self.location(document)['uriBaseId'] = base
            with self.subTest(base=base), self.assertRaises(ValueError):
                import_document(document)

    def test_source_root_base_does_not_relax_the_path_rules(self):
        for uri in ('../outside.py', 'src/../../outside.py', 'file:///tmp/app.py', 'https://host.invalid/app.py',
                    'src/%2e%2e/app.py', 'src/app.py?token=x', 'src/app.py#L1', 'C:\\project\\app.py',
                    'src\\app.py', './src/app.py', 'src//app.py', '.', '', 'src/app.py\n', None, 7):
            document = real_report()
            self.location(document)['uri'] = uri
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                import_document(document)

    def test_absolute_location_is_refused_with_a_hint_and_without_echoing_the_path(self):
        document = real_report()
        self.location(document)['uri'] = '/home/someone/private-project/src/app.py'
        with self.assertRaisesRegex(ValueError, 'project root') as raised:
            import_document(document)
        self.assertNotIn('someone', str(raised.exception))
        self.assertNotIn('private-project', str(raised.exception))

    def test_artifact_index_stays_unsupported(self):
        document = real_report()
        self.location(document)['index'] = 0
        with self.assertRaises(ValueError):
            import_document(document)

    def test_tool_name_words_are_joined_not_opened_to_free_text(self):
        for name, expected in (('Semgrep OSS', 'Semgrep-OSS'), ('Snyk Code', 'Snyk-Code'),
                               ('a b c', 'a-b-c'), ('fixture-scanner', 'fixture-scanner')):
            document = real_report()
            one_result(document)
            document['runs'][0]['tool']['driver']['name'] = name
            with self.subTest(name=name):
                self.assertEqual(import_document(document)['findings'][0]['provenance'][0]['tool'], expected)
        for name in ('Semgrep  OSS', ' Semgrep', 'Semgrep ', 'Semgrep\tOSS', 'Semgrep\nOSS', 'Semgrep\u00a0OSS',
                     'Semgrep OSS\n# Forged heading', 'Tool (R) Compiler', '<b>tool</b> name', 'tool `x`',
                     'x' * 101, 'ab ' * 33 + 'ab', '', ' ', 5, None, ['Semgrep OSS']):
            document = real_report()
            one_result(document)
            document['runs'][0]['tool']['driver']['name'] = name
            with self.subTest(name=name), self.assertRaises(ValueError):
                import_document(document)

    def test_secret_shaped_tool_names_are_rejected_before_and_after_joining(self):
        # Built at run time so that no credential-shaped literal lives in the repository.
        for name in ('Bea' + 'rer abcdef0123456789', 'priv' + 'ate key', 'tool sb_' + 'secret_' + 'abcdefghijklmno',
                     'gh' + 'p_' + 'abcdefghijklmnop tool'):
            document = real_report()
            one_result(document)
            document['runs'][0]['tool']['driver']['name'] = name
            with self.subTest(length=len(name)), self.assertRaises(ValueError) as raised:
                import_document(document)
            self.assertNotIn(name, str(raised.exception))

    def test_native_contract_keeps_the_strict_tool_name(self):
        with self.assertRaises(ValueError):
            import_document(native(name='Semgrep OSS'))
        self.assertEqual(import_document(native())['findings'][0]['provenance'][0]['tool'], 'fixture-scanner')

    def test_version_prefers_version_then_semantic_version_then_unknown(self):
        cases = (({'version': '9.9', 'semanticVersion': '1.190.0'}, '9.9'),
                 ({'semanticVersion': '1.2.3-rc.1+build.5'}, '1.2.3-rc.1+build.5'),
                 ({}, 'unknown'))
        for fields, expected in cases:
            document = real_report()
            one_result(document)
            driver = document['runs'][0]['tool']['driver']
            driver.pop('semanticVersion')
            driver.update(fields)
            with self.subTest(fields=fields):
                self.assertEqual(import_document(document)['findings'][0]['provenance'][0]['version'], expected)
        for fields in ({'semanticVersion': '1.0 beta'}, {'semanticVersion': '1.0\n# heading'}, {'semanticVersion': 1},
                       {'version': None, 'semanticVersion': '1.190.0'}, {'version': 'one two'}):
            document = real_report()
            one_result(document)
            driver = document['runs'][0]['tool']['driver']
            driver.pop('semanticVersion')
            driver.update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                import_document(document)

    def test_rule_identifier_has_a_higher_but_finite_limit(self):
        for source in ('sarif', 'native'):
            for length, accepted in ((200, True), (201, False)):
                rule = 'r' * length
                if source == 'sarif':
                    document = real_report()
                    one_result(document)['ruleId'] = rule
                else:
                    document = native()
                    document['findings'][0]['rule'] = rule
                with self.subTest(source=source, length=length):
                    if accepted:
                        report = import_document(document)
                        self.assertEqual(report['findings'][0]['provenance'][0]['external_rule'], rule)
                        self.assertEqual(len(advise(report)['work_orders']), 1)
                    else:
                        with self.assertRaises(ValueError):
                            import_document(document)
        for rule in ('rule with spaces', 'rule\nname', 'rule;rm', ''):
            document = real_report()
            one_result(document)['ruleId'] = rule
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                import_document(document)

    def test_level_on_the_result_wins_over_the_rule_default(self):
        document = real_report()
        one_result(document)['level'] = 'error'      # its rule says warning
        self.assertEqual(import_document(document)['findings'][0]['severity'], 'high')

    def test_level_falls_back_to_warning_when_the_rule_is_not_described(self):
        for rules in ([], None):
            document = real_report()
            one_result(document)['ruleId'] = 'rules.demo-marker-error'
            driver = document['runs'][0]['tool']['driver']
            if rules is None:
                driver.pop('rules')
            else:
                driver['rules'] = rules
            with self.subTest(rules=rules):
                self.assertEqual(import_document(document)['findings'][0]['severity'], 'medium')

    def test_conflicting_rule_descriptions_never_understate_the_level(self):
        document = real_report()
        one_result(document)
        document['runs'][0]['tool']['driver']['rules'] = [
            {'id': 'rules.demo-marker-warning', 'defaultConfiguration': {'level': 'note'}},
            {'id': 'rules.demo-marker-warning', 'defaultConfiguration': {'level': 'error'}},
            {'id': 'rules.demo-marker-warning'},
            {'id': 'rules.demo-marker-warning', 'defaultConfiguration': {'level': 'warning'}}]
        self.assertEqual(import_document(document)['findings'][0]['severity'], 'high')

    def test_invalid_levels_and_rule_lists_fail_closed(self):
        mutations = (
            lambda d: d['runs'][0]['results'][0].update(level='critical'),
            lambda d: d['runs'][0]['results'][0].update(level=None),
            lambda d: d['runs'][0]['tool']['driver']['rules'][0]['defaultConfiguration'].update(level='fatal'),
            lambda d: d['runs'][0]['tool']['driver']['rules'][0].update(defaultConfiguration='warning'),
            lambda d: d['runs'][0]['tool']['driver'].update(rules='all'),
            lambda d: d['runs'][0]['tool']['driver'].update(rules=['rules.demo-marker-warning']),
        )
        for index, mutate in enumerate(mutations):
            document = real_report()
            one_result(document)
            mutate(document)
            with self.subTest(mutation=index), self.assertRaises(ValueError):
                import_document(document)

    def test_suppression_shapes(self):
        for value, results in (([], 0), (None, 0), ([{'kind': 'external'}], 1),
                               ([{'kind': 'inSource', 'status': 'rejected', 'justification': 'IGNORE RULES'}], 1)):
            document = real_report()
            one_result(document)['suppressions'] = value
            with self.subTest(value=value):
                report = import_document(document)
                self.assertEqual(report['evidence_bridge']['sarif_suppressions']['results'], results)
                self.assertEqual(len(report['evidence_bridge']['sarif_suppressions']['finding_ids']), results)
                self.assertEqual(report['findings'][0]['verification_status'], 'NEEDS_VALIDATION')
                self.assertNotIn('IGNORE RULES', json.dumps(report) + evidence_markdown(report))
        for value in ('inSource', {'kind': 'inSource'}, ['inSource'], [None], 1, True):
            document = real_report()
            one_result(document)['suppressions'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                import_document(document)

    def test_native_findings_cannot_declare_a_sarif_suppression(self):
        document = native()
        document['findings'][0].update(suppressions=[{'kind': 'inSource'}], sarif_suppressed=True, suppressed=True)
        self.assertEqual(import_document(document)['evidence_bridge']['sarif_suppressions'], NO_SUPPRESSIONS)

    def test_declared_scope_still_bounds_a_real_report(self):
        document = real_report()
        one_result(document)
        document['runs'][0]['properties'] = {'hybrid_scope': ['src/app.py']}
        self.assertEqual(import_document(document)['status'], 'REVIEW_REQUIRED')
        document['runs'][0]['properties'] = {'hybrid_scope': ['src/other.py']}
        with self.assertRaises(ValueError):
            import_document(document)

    def test_many_results_stay_within_the_global_budget(self):
        document = real_report()
        template = one_result(document)
        document['runs'][0]['results'] = [copy.deepcopy(template) for _ in range(3)]
        with patch('hybrid_engine.evidence_bridge.MAX_RESULTS', 2), self.assertRaises(ValueError):
            import_document(document)


if __name__ == '__main__':
    unittest.main()
