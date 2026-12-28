---
name: Feature request
about: Propose a new source adapter, XBRL metric mapping, retrieval stage, or eval check
title: "[Feature] "
labels: enhancement
assignees: ''
---

## Problem / Motivation
Describe the analytical or engineering gap you want to solve.

## Proposed Design
Outline how this fits within the `earnings-intel` guardrails:
- Public, reproducible data sources only (or pluggable `SourceAdapter`)
- Point-in-time (`filed_date <= as_of`) preservation
- Zero LLM-computed financial figures

## Acceptance Criteria & Tests
- [ ] Unit tests with offline fixtures (no live network calls in CI)
- [ ] `make lint` (`ruff` + `mypy --strict`) passes
- [ ] `make eval` regression gate passes
