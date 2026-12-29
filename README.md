# Master of Battles Art Studio

[Open the LAN studio](https://192.168.1.112:8096/) as `admin`. The host uses the game's self-signed certificate. Compare the browser's SHA-256 fingerprint with the host before entering credentials.

```sh
ssh -F /dev/null -o IdentitiesOnly=yes -i ~/.ssh/gaston bardiel@192.168.1.112 'cd masterofbattles && openssl x509 -in tls/server.crt -noout -fingerprint -sha256 && cat studio/data/password'
```

## Workflow

1. Search by name, school or ID, or filter by category, race and status. Missing means no standalone illustration in the studio. A creature may still have a procedural figure in Godot.
2. Open a card. Upload artwork makes a new current version. Add reference keeps an image for editing without replacing the current one. Use still PNG, JPEG or WebP files under 12 MiB and up to 16 megapixels.
3. Use Set API key to configure OpenAI. Keys are stored as private plaintext files on the server. Only submit artwork you intend to share with the selected provider. The server sends a request only when you confirm Generate.
4. Save a prompt or select Edit preview and describe changes. Check the reference dropdown before generating. Select None for text-only generation. Choose one to four outputs and a transparent or opaque background.
5. View results under Versions. Select a version and use Set current to switch or restore. Download PNG to export. Only the separate Publish to Game action deploys battle sprites to the live server.

History includes model, prompt, settings, status and estimated OpenAI usage costs. The estimate uses uncached rates of $5 per million text input tokens, $8 per million image input tokens and $30 per million output tokens. Missing usage and alternative providers are excluded. Check actual charges with your provider. See [Flare](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare) and [Sunburst](https://developers.openai.com/api/docs/models/gpt-image-2.6-sunburst).

## Operations

From the Art Studio repository after Godot editor import, run `./sync.sh` to refresh the catalogue and deploy to the configured host. Wait for active jobs to finish first. The script uses the local Godot binary, exports game definitions and copies the runtime PNGs. It splits horizontal terrain atlases into individual tiles. Missing game units are archived and selected studio versions are retained. Raw source sheets are excluded.

The host layout under `~/masterofbattles/studio` uses `src` for Docker Compose, `catalog` for game imports and `data` for the SQLite database, credentials and images. Keep data private. For consistent backups stop the studio container before copying the entire data directory. Run one Gunicorn worker. The job pool processes one request at a time and flags interrupted jobs on restart.

The optional second provider must implement OpenAI Images generation and multipart edits, including PNG base64 responses and the same options. Set `STUDIO_IMAGE_ENDPOINT` (HTTPS base URL including /v1) and `STUDIO_IMAGE_MODEL` (distinct model ID) in the server's `src/.env`, then recreate the container. Set its separate key in Settings. Remove the old provider key before changing endpoints.

Run the isolated workflow test from this directory with dependencies from requirements.txt installed.

```sh
python3 -m unittest -v test_studio.py
```

## Google AI Studio

Create a [Gemini API key](https://aistudio.google.com/apikey) for a project with image generation access. Open Settings (or Set API key), choose Google AI Studio, paste the key and save. The host stores it in a separate plaintext file at `data/google`. Choose the same provider to replace or remove the key.

In a card, select a Google model such as Nano Banana 2. Choose None for a new image or select a reference to edit. Confirm Generate to send the prompt and optional reference to Google. Each request asks for one 1K image with automatic quality. The resolution menu selects aspect ratio. Exact pixel dimensions depend on Google. Check Google for billing. Studio excludes Gemini from OpenAI cost estimates.

Select Google AI Studio in Settings and choose **Test saved Google key** to list supported Nano Banana models without generating an image. This checks the saved key, independent of any unsaved input. Model visibility does not guarantee available quota.

History shows elapsed time while generating. For new Google errors it displays the provider message and quota details when available. A countdown appears when Google supplies a retry delay. To retry manually, choose Reuse settings and confirm Generate. No automatic retries are sent.

The footer links to the deployed GitHub commit. Use `git archive HEAD Dockerfile REVISION app.py requirements.txt compose.yaml static` to package a release. Git expands REVISION to the full commit hash during export. An unexpanded checkout displays Local build.

Creature cards suggest a right-facing pixel art sprite. Use **Pixel art prompt** to replace the editor text with the suggested prompt and select transparency. This switches older Google models to Nano Banana 3. Choose **Edit preview** to use an existing version as reference. Keep **Background** set to **transparent** and confirm Generate to create a separate version. The checkerboard is a preview aid and stays out of the downloaded PNG. Check History for a warning if the provider returns an opaque image.

## Export to Game

1. Choose **Set current** on the version you want for each asset. Uploads become current immediately. Generated alternatives require selection.
2. Open **Export ZIP**, review the names and version numbers, then choose **Download ZIP**. The download reflects current selections at download time. Original game files, references, prompts, credentials and unselected versions are excluded.
3. In the Art Studio repository, run the following with Python 3.10 or later. Adjust the paths if your game or download is elsewhere.

```sh
python3 import_art.py ~/Downloads/master-of-battles-art.zip ../masterofbattles
```

The importer checks SHA-256 digests, skips identical PNGs and refuses to overwrite locally modified images. It writes to `scripts/studio_art/<category>/<asset-id>.png` and records the latest export in `scripts/studio_art/manifest.json`. Files missing from a later export remain in place. To restore a previous version, select it in Studio and repeat the export. To restore a procedural figure, remove the corresponding imported PNG from the game.

The battle renderer uses creature and hero PNGs with a procedural fallback. For a separate game checkout without this integration, apply the included patch once from the studio repository with `git -C ../masterofbattles apply "$PWD/godot-battle-art.patch"`. Other categories are packaged for review without replacing map textures, terrain atlases or building art.

Open the game in Godot to import textures. Review and commit the game changes separately. The existing `tools/build_web.sh` includes the scripts directory. Rebuild and publish the game to update the live web version. Exporting from Studio does not publish the game.

## Reference another studio card

Open the destination card and select **Choose from studio**. Search by name, race, category, ID or version number. Switch from **Current artwork** to **All versions** for older versions, unused generations and uploaded references. Select a thumbnail to attach that exact version. **Clear** returns to text-only generation. The source card stays unchanged, and **Reuse settings** restores the original reference even if the source's current artwork has changed. Confirm Generate only if you want to send the selected image and prompt to the provider.

## Manage graphic resources

Use **New resource** for any of the seven categories. The category and ID form a permanent key used by the game, exports, artwork and jobs. **Edit resource** changes the display name, race and tag. Studio edits stay in Studio. Adding a creature here does not define a playable unit in Godot.

**Delete** removes the resource from active counts, new reference searches and future ZIP exports. **Deleted & history** shows changes and lets you inspect the artwork, download versions and restore the same resource. Saved prompts, versions, selected art and generation jobs are retained. Previous downloads and imported game files stay intact.

## Compare units with Godot

From this repository, after importing the project in Godot, run:

```sh
./sync_units.sh --check
./sync_units.sh --apply
```

The first command previews changes and projected active counts. The second reads the game again and applies the complete snapshot over SSH. Refresh the studio after a terminal sync. Alternatively, run `./sync_units.sh` to write `godot-catalog.json`, then choose **Check Godot → Choose catalog** and review before selecting **Apply catalog**. The default project is `../masterofbattles`. Override it with `GAME_DIR` and the engine with `GODOT`.

Checks run on demand. They compare creatures, heroes and buildings by ID. The first detailed check records unit stats as a baseline. Future checks report changes including combat stats and keywords. A renamed ID is a removal and an addition. Missing game entries move to Deleted and return with their history if reintroduced. Manually deleted entries stay deleted until restored. A manually restored entry stays active even while absent from Godot. Studio-created entries remain independent. Keep stable IDs distinct from upcoming game definitions. Local field edits persist until the corresponding game field changes.

## Switch projects

Use the header menu to switch projects or **+ New project** to start a blank library. Choose a unique lowercase ID, comma-separated categories (letters only) and optional art direction for new prompts. Project IDs and categories are fixed at creation. Set up provider keys separately in each project.

The root URL opens Master of Battles. Bookmark `/?project=sky-harbor` for a project with ID `sky-harbor`. Separate tabs can use different projects. Running jobs finish in their original project. The same admin login can access all projects. The switcher organizes libraries and does not provide separate user permissions.

Master of Battles retains the original database, catalog sync and Play link. Additional projects keep their database, keys and settings under `data/projects/<id>/`. Back up the entire data directory. Each ZIP includes the project ID in the filename and manifest. Extract different projects into separate destinations because their internal paths can overlap.

## Publish battle artwork

In Master of Battles, choose **Publish to Game** to compare current creature and hero versions against the installed game. Review updated sprites, removals and any IDs outside the build roster. **Back up and publish** freezes that selection and starts a server build. The dialog can be closed and reopened while it runs. After verification, refresh the game on port 8095. Keep at least one selected sprite. Use **Export ZIP** for other artwork or to update a local checkout.

Publishing uses the fixed server game source snapshot. It neither commits to the game repository nor syncs game code. A changed live pack blocks publishing until the server build kit is refreshed. The worker tests the exported battle scene, backs up the two changed files, replaces them, compares the HTTPS responses with the staged files and restores the previous files if verification fails. It retains the last three successful backup directories under `studio/publisher/state`.

The separate publisher service uses `publish.compose.yaml` in the server's `studio/src`. Its setup requires a matching game checkout under `studio/publisher/base` with `tools/build_web.sh`, the source scripts, scenes, project.godot and the matching Studio art manifest. The kit also contains the Godot Linux binary named `godot`, `web_nothreads_release.zip`, `catalog.json` from the matching game and `state/initial` containing the matching live index.pck SHA-256. Create the empty queue directory `studio/data/publish` and state directory as the service user. Deploy Publisher.Dockerfile, publisher.py, verify_sprites.gd and publish.compose.yaml to studio/src and run `docker compose -p mobpublisher -f publish.compose.yaml up -d --build --force-recreate` while idle. The worker has no access to Studio keys, game TLS private key or Docker socket.

### Download to the local game folder

In **Publish to Game → Local Godot project**, choose **Download to game folder** and select the directory containing `project.godot`. Allow the browser to write files and confirm the number of changes. The studio saves current generated and uploaded artwork across categories under `scripts/studio_art/`, verifies checksums, skips identical PNGs and protects local edits. It leaves unrelated files and previously downloaded art in place. Reopen Godot to import the textures. This action works independently of the live web build.

If your browser does not offer directory writing, **Download ZIP** in the same dialog and use the import command above.

After a direct game deployment, follow [Refresh the publisher](PUBLISHER_REFRESH.md) before publishing artwork again.
