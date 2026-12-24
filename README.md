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
5. View results under Versions. Select a version and use Set current to switch or restore. Download PNG to export. Studio changes never overwrite game files or deploy a game build.

History includes model, prompt, settings, status and estimated OpenAI usage costs. The estimate uses uncached rates of $5 per million text input tokens, $8 per million image input tokens and $30 per million output tokens. Missing usage and alternative providers are excluded. Check actual charges with your provider. See [Flare](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare) and [Sunburst](https://developers.openai.com/api/docs/models/gpt-image-2.6-sunburst).

## Operations

From the project root after Godot editor import, run `tools/art_studio/sync.sh` to refresh the catalogue and deploy to the configured host. Wait for active jobs to finish first. The script uses the local Godot binary, exports game definitions and copies the runtime PNGs. It splits horizontal terrain atlases into individual tiles. It retains older entries and selected studio versions. Raw source sheets are excluded.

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
