# Marine showcase and album publishing

This workflow uses the latest owner ledger, not model guesses. Run locally with the original SSD attached, after checking your worktree and installing the package. Never delete originals or publish private notes. The example paths are shell variables, not committed personal data.

```sh
R="$WS/reports"
L="$R/owner-ledgers"
SRC="/Volumes/Sid_DJI_SSD/DCIM"
python scripts/klip_highlight_library.py build --reports "$R" --ledgers "$L"
python scripts/klip_highlight_library.py conflicts --reports "$R"
python scripts/klip_highlight_library.py top --reports "$R" --sport snorkeling --by-animal --limit 100
python scripts/klip_highlight_library.py export --reports "$R" --trusted-source-root "$SRC" --sport snorkeling --purpose highlight keep --dry-run
python scripts/klip_highlight_library.py export --reports "$R" --trusted-source-root "$SRC" --sport snorkeling --purpose highlight keep
python scripts/klip_highlight_library.py showcase --reports "$R" --ledgers "$L" --sport snorkeling --by-animal --per-animal 0 --require-complete --out "$R/highlight-library-v1/marine-public-candidate"
python scripts/klip_highlight_library.py collection --reports "$R" --ledgers "$L" --sport snorkeling
python scripts/klip_stage_albums.py --collection "$R/highlight-library-v1/site/snorkeling" --out "$R/adventure-album-stage" --dry-run
python scripts/klip_stage_albums.py --collection "$R/highlight-library-v1/site/snorkeling" --out "$R/adventure-album-stage"
```

Resolve conflicts using the commands printed by the conflicts report before exporting. Check the collection summary for missing exports; do not proceed if nonzero. Review all clips and posters for visible people, private information, audio, and location disclosure before upload. For the public site use the exact-trim showcase, not expanded sequences. Keep candidate exports and the upload staging folder private. An album upload plan is not a publication authorization.

The staging folder contains one copy per video byte digest and a CSV of album memberships. Upload each selected file once in Google Photos, then add it to each applicable album. Reels are excluded by default; pass the exact SHA-256 of a separately watched and approved collection reel with --approve-reel-sha256. Build the reel with the existing reel command and pass its folder to collection --reel. For additional sports use repeated --collection paths for ski and bike when ready. No Google credentials, network upload, or sharing is performed by this script. Google Photos links are for browsing, not stable website playback. Use a separate stable HTTPS host for public media. Album links can be published separately only after owner approval.

See the companion marine importer branch in sids-neural-net for site staging. The raw camera masters stay local.
