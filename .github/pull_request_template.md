## What this changes

## How it was checked
- [ ] `python -m pytest` passes (tests never act on the PC: `DPAD_DRY_RUN=1`)
- [ ] If `web/pad` changed: `web/legacy` was rebuilt (`node build-legacy.mjs` in `tools/`)
- [ ] Tried on a real PC or iPad (say which versions), or say that it was not

## Checklist
- [ ] No names, addresses, network or device names, or other personal details anywhere
- [ ] A new package is pinned with hashes in `requirements.lock.txt` and listed in `THIRD_PARTY.md`
- [ ] My own work, or its licence allows use in an MIT project
