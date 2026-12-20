---
name: Bug report
about: Report a reproducible Fraud-Cascade-QML problem
title: "[Bug] "
labels: ""
assignees: ""
---

## Summary

What were you trying to do, and what stopped you?

## Environment

- OS, version and CPU architecture
- Python version (`python --version`)
- Commit or release
- Launch command, browser or Docker version if relevant

## Data and model context

Select the applicable source and provide the run ID, split and artifact verification status if available.

- [ ] Synthetic simulator
- [ ] Trained synthetic demo
- [ ] Real ULB data
- [ ] Manual fallback
- [ ] Other or unknown

## Steps to reproduce

1. Describe the starting state.
2. List commands or clicks and a minimal synthetic input.
3. Identify where the problem occurs.

## Expected behavior

## Actual behavior

Include the visible error message and whether the failure repeats.

## Redacted logs

Paste only relevant lines from `service-data/desktop/logs/desktop.log`, other logs under `service-data/` or `docker compose logs portal`. Remove secrets, personal paths and transaction details. Do not attach datasets, databases or the entire log directory.
