import 'package:flutter_test/flutter_test.dart';
import 'package:brainstormer/core/utils/result_markdown.dart';

void main() {
  group('resultToMarkdown', () {
    test('renders legacy Brief sections as headings', () {
      final md = resultToMarkdown({
        'executive_summary': 'A clear summary.',
        'assumptions_risks': 'Dependencies and risks here.',
        'open_questions': ['Should ideas be deletable?'],
      });
      expect(md, contains('## Executive summary'));
      expect(md, contains('A clear summary.'));
      expect(md, contains('## Assumptions, dependencies and risks'));
      expect(md, contains('- Should ideas be deletable?'));
      expect(md, isNot(contains('{')));
    });

    test('renders typed design specs as readable bullets', () {
      final md = resultToMarkdown({
        'architecture': 'Flask API with SQLite.',
        'screen_specs': [
          {
            'name': 'IdeaList',
            'purpose': 'Browse ideas',
            'components': ['table', 'filters'],
            'states': ['loading', 'empty'],
          },
        ],
        'endpoint_specs': [
          {'method': 'GET', 'path': '/api/ideas', 'auth': 'JWT'},
        ],
      });
      expect(md, contains('## Screens (structured)'));
      expect(md, contains('- Name: IdeaList'));
      expect(md, contains('Components:'));
      expect(md, contains('table, filters'));
      expect(md, contains('## API contracts (structured)'));
      expect(md, contains('GET /api/ideas'));
    });

    test('title-cases unknown keys', () {
      final md = resultToMarkdown({'new_action_field': 'value'});
      expect(md, contains('## New Action Field'));
      expect(md, contains('value'));
    });

    test('handles empty output', () {
      expect(resultToMarkdown(null), 'No content.');
    });

    test('renders user stories in US-XX/AC-XX format (BUG.105)', () {
      final md = resultToMarkdown({
        'stories': [
          {
            'id': 'US-01',
            'number': 'US1',
            'title': 'Vulnerability Scanning',
            'as_a': 'Security Team Lead',
            'i_want': 'To automatically scan my codebase for known vulnerabilities',
            'so_that': 'I can prioritize remediation efforts and reduce security risks.',
            'acceptance_criteria': [
              'Given a codebase is uploaded when scanning runs then vulnerabilities are listed',
              'AC2: Given a critical CVE exists when scanning runs then it is rated critical',
            ],
          },
          {
            'id': 'US-02',
            'title': 'Technical Health Report Generation',
            'as_a': 'DevOps Engineer',
            'i_want': 'To receive a detailed technical health report',
            'so_that': 'I can understand overall quality',
            'acceptance_criteria': [
              'Given a scan completes when I open the report then scores are shown',
            ],
          },
        ],
      });
      expect(md, contains('US-01: Vulnerability Scanning'));
      expect(
        md,
        contains(
          'As a Security Team Lead, I want to automatically scan my codebase '
          'for known vulnerabilities, so that I can prioritize remediation '
          'efforts and reduce security risks.',
        ),
      );
      expect(md, contains('Acceptance Criteria:'));
      expect(
        md,
        contains('- AC-01: Given a codebase is uploaded when scanning runs'),
      );
      expect(md, contains('- AC-02: Given a critical CVE exists'));
      expect(md, contains('US-02: Technical Health Report Generation'));
      // Stories separated by a blank line; no raw field dump.
      expect(md, contains('\n\nUS-02:'));
      expect(md, isNot(contains('Id: US-01')));
      expect(md, isNot(contains('Number: US1')));
      expect(md, isNot(contains('Title: Vulnerability')));
    });

    test('renders structured Brief functional requirements (BUG.108)', () {
      final md = resultToMarkdown({
        'executive_summary': 'A clear problem for busy teams.',
        'user_personas': ['Busy founder: needs weekly reports'],
        'product_scope': {
          'must_have': ['Dashboard'],
          'nice_to_have': ['Exports'],
        },
        'functional_requirements': [
          {
            'id': 'FR-01',
            'title': 'Weekly report',
            'description': 'Users generate a weekly report.',
            'acceptance_criteria': [
              'Given data When scheduled Then a report is sent',
            ],
          },
          {
            'id': 'FR-02',
            'title': 'CSV export',
            'description': 'Users export results as CSV.',
            'acceptance_criteria': [],
          },
        ],
      });
      expect(md, contains('## Functional Requirements'));
      expect(md, contains('FR-01: Weekly report'));
      expect(md, contains('Users generate a weekly report.'));
      expect(
        md,
        contains('- AC-01: Given data When scheduled Then a report is sent'),
      );
      expect(md, contains('FR-02: CSV export'));
      expect(md, contains('## Product scope'));
      expect(md, contains('Must Have:'));
      expect(md, contains('Dashboard'));
    });
  });
}
