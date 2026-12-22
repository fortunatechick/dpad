# Contributing

Thank you. Reports and small fixes are very welcome.

## The most useful things

- **Test reports.** Windows 10, old iPads, music players, Firefox, Opera, Vivaldi and ARM PCs need them. Say what you tried and what happened.
- **Apps and ready-made pages.** They are data only: [docs/PACKS.md](docs/PACKS.md).

Open an issue using one of the forms. Report security problems privately: [SECURITY.md](SECURITY.md).

## Changing code

Set up as in [docs/DEVELOPING.md](docs/DEVELOPING.md) and read [docs/DESIGN.md](docs/DESIGN.md), including its safety rules.

- Keep changes small and match the style around them. No frameworks.
- Text shown to people is short, plain British English.
- Every option needs a sensible default.
- No telemetry, no CDN, no new network calls without discussion.
- Original work only, or work whose licence fits an MIT project.
- No names, addresses, device or network names, or other personal details anywhere.
- Run `python -m pytest`. If you changed `web/pad`, rebuild `web/legacy`.
- A new package must be pinned with hashes in `requirements.lock.txt` and listed in `THIRD_PARTY.md`.

In the pull request, say what you tried it on, or that you did not.

Contributions are under the [MIT licence](LICENSE). Please follow the [code of conduct](CODE_OF_CONDUCT.md).
