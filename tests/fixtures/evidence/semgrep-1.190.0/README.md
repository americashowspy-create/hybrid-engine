# Real Semgrep reports used as regression fixtures

`findings.sarif` and `no-findings.sarif` are **unmodified output of Semgrep 1.190.0**,
produced on 2026-12-24 with one local rule file, no network and no login, on the
synthetic sample below. They contain no real project code, path or credential.
Do not edit them by hand: a test that needs a different shape changes a copy in memory.

SHA-256:

- `findings.sarif`: `1e47756980d7abd6f4ad415d2204143fe2bcb9f713f06ca32619ff21d1e8f7d1`
- `no-findings.sarif`: `8015bd975a1fa6c32086fb786e73e7e62fb17130e91a1e56a705ee52ca981b67`

## What the reports exercise

| Shape in the real report | Where |
| --- | --- |
| Tool name with a space (`Semgrep OSS`) and version only in `semanticVersion` | both files |
| `uriBaseId: "%SRCROOT%"` on every location | `findings.sarif` |
| No `level` on results; the level is in the rule's `defaultConfiguration` | `findings.sarif` |
| Rule identifier longer than 100 characters (Semgrep prefixes the rule path) | `src/long_rule.py` |
| A finding silenced in source (`# nosemgrep`) kept as a `suppressions` entry | `src/silenced.py` |
| A path with spaces, written unencoded | `src/sub dir/my file.py` |
| A scan with no findings | `no-findings.sarif` |

## How they were produced

Semgrep was installed from PyPI into a throwaway virtual environment, outside any
project. From the sample's root folder:

```bash
semgrep scan --metrics=off --disable-version-check --quiet --sarif \
  --config rules/demo.yaml --output findings.sarif src
semgrep scan --metrics=off --disable-version-check --quiet --sarif \
  --config rules/demo.yaml --output no-findings.sarif src/clean.py
```

`rules/demo.yaml` holds four rules, all `languages: [python]` with the message
`Synthetic marker call used to exercise report import.`:

| id | severity | pattern |
| --- | --- | --- |
| `demo-marker-warning` | `WARNING` | `marker_warning(...)` |
| `demo-marker-error` | `ERROR` | `marker_error(...)` |
| `demo-marker-info` | `INFO` | `marker_info(...)` |
| `demo-long-rule-identifier-kept-over-one-hundred-characters-to-match-the-doubled-names-used-by-public-rule-registries` | `WARNING` | `marker_long(...)` |

The sample files each start with a one-line docstring and two blank lines, then:

- `src/app.py`: `def handle(value):` with `first = marker_warning(value)`,
  `second = marker_error(first)` and `return marker_info(second)` on lines 5 to 7.
- `src/sub dir/my file.py`: `return marker_warning(value)` on line 5.
- `src/silenced.py`: `return marker_warning(value)  # nosemgrep` on line 5.
- `src/long_rule.py`: `return marker_long(value)` on line 5.
- `src/clean.py`: `return value` on line 5.

Paths in a Semgrep report are relative to the folder Semgrep ran in. Run from the
parent folder, the same scan writes `project/src/app.py`; given an absolute target,
it writes an absolute path, which the import refuses.
