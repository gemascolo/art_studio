# Refresh the Master of Battles publisher

After deploying game code directly to port 8095, run these commands from the standalone Art Studio repository. A normal **Publish to Game** operation maintains its own release record and needs no refresh.

```bash
./refresh_publisher.sh --check
./refresh_publisher.sh --apply
./refresh_publisher.sh --check
```

**Check** compares the live game pack with the publisher's recorded SHA-256. Matching hashes end the check immediately. When they differ, it reads the game version from the live pack, resolves the abbreviated commit in the local game repository and builds that commit in a temporary directory. It compares the catalog, embedded version, web engine files, battle sprite IDs and recorded PNG checksums. It does not install anything.

**Apply** repeats the checks and prints a backup path. Keep that path. It briefly pauses Studio on port 8096 and its publisher, rechecks the live pack and previous release, replaces the source and catalog, updates the release and bootstrap records, then checks for a fresh publisher heartbeat before restarting Studio. The game server stays online. The script skips installation when the hashes already match.

## Requirements

- The game repository defaults to `../masterofbattles`. Set `GAME_DIR` to use another checkout containing the deployed commit, the Godot binary named `godot`, and the reviewed web build script. Install the matching Godot web template. The script uses Git archives and leaves working files untouched.
- Use Bash, Python 3, Git and SSH access to `bardiel@192.168.1.112` via `~/.ssh/gaston`. The server helper `replace_publisher.sh` runs over SSH. Both Docker containers must be running.
- Finish generations and publications first. Avoid concurrent game deployments and keep the terminal connected until completion.

## Safeguards and limitations

A pack checksum alone cannot identify the code that built it. The live game must expose its Git commit through `res://scripts/ui/game_version.gd`. A development build, missing or ambiguous commit, changed build script, incompatible engine files, or changed battle sprite baseline requires investigation. The script checks for the same battle sprite IDs in both builds and compares the source PNGs to the publisher record. It cannot verify the source pixels of an independently built pack. Use this workflow for direct code deployments with unchanged battle artwork.

Never update only the recorded checksum. That would let the next Studio publication overwrite the live game code with an older copy. The unit catalog command `./sync_units.sh` updates the Studio library separately. Avoid the old studio copy inside the game repository.

## Verification and recovery

After the final check, open **Master of Battles → Publish to Game** on port 8096. Verify the expected pending artwork. The dialog shows selected sprites, while the worker heartbeat confirms the installed roster. No test publication is necessary.

Before another deployment, restore the previous publisher if needed. Substitute the actual backup path printed by **Apply**.

```bash
./refresh_publisher.sh --undo ./publisher-before.XXXXXX
```

Undo verifies that the live pack still belongs to that backup. It restores the previous publisher and its checksum mismatch, leaving the game untouched. A failed installation attempts automatic recovery. If SSH or the host fails, inspect `~/masterofbattles/studio/publisher`, the backup directory, both containers and the live checksum before retrying.
