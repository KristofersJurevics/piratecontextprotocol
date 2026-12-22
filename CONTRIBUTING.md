# Contributing to Pirate Context Protocol

For a protocol change, identify the affected profile and section of the [technical specification](docs/specification/pcp-0.5-rev4.md). For an application, a small manifest and a working handler are a useful starting point. The [examples](examples/README.md) run locally.

## Development

Use Python 3.11 or newer. From a clean checkout with uv on your path, run the following commands on a POSIX host.

```sh
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
uvx ruff@0.17.8 check src tests tools kit experiments examples
uvx ruff@0.17.8 format --check src tests tools kit experiments examples
```

The suite runs against synthetic grants in temporary databases. The Rev. 4 cases in `tests/fixtures/rev4` include 90 parser vectors and 14 HTML or Markdown bodies. Set `PCP_KIT_ROOT` only to compare against another complete copy. Pandoc enables an additional plain-text rendering check if installed.

Keep new examples reproducible with a local node. Explain the behavior before and after the change, add a focused test and update the [relevant guide](docs/README.md). Run examples only with synthetic data. Remove capability URLs, contact profiles and private contents from screenshots or reports. A single browser trial can support an observation about that client and mode.

## Check a release locally

```sh
uv build --out-dir dist
.venv/bin/python tools/build_kit.py --out dist
.venv/bin/python tools/check_release.py dist
```

The kit builder uses uv to install the wheel in a new environment. It checks all four sample applications and runs the extracted kit's tests. The release checker inspects the source distribution, wheel and ZIP and verifies documentation links. Use a fresh output directory when comparing a new release. These commands do not upload artifacts.

Run the [Docker first start](docs/deployment/docker.md#first-start) against an empty volume, restart and verify that the same workspace is still present. The GitHub workflow uses a separate Compose project for this test.
