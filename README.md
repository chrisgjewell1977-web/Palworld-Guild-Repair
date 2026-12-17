# Palworld Guild Repair

**[Download PalworldGuildRepair.exe for Windows x64](https://github.com/chrisgjewell1977-web/Palworld-Guild-Repair/releases/latest/download/PalworldGuildRepair.exe)** · [Release notes and SHA-256 checksum](https://github.com/chrisgjewell1977-web/Palworld-Guild-Repair/releases/latest)

**Does the Monitoring Stand forget which jobs you allowed your Pals to do?** In the reported world, individual **Work Preferences** checkboxes reset as soon as the player closed and reopened the stand. Pals kept doing jobs the player had switched off. Both the basic and High Quality Monitoring Stands had the same problem.

The Pals were still in the save, but many were missing from the guild's list. Restoring those missing entries fixed the problem in that world. This app checks every Pal in each supported Steam single-player world and adds back the missing entries. It uses the IDs it finds in your own save.

**Quick start** — Close Palworld, let Steam finish syncing, then double-click [PalworldGuildRepair.exe](https://github.com/chrisgjewell1977-web/Palworld-Guild-Repair/releases/latest/download/PalworldGuildRepair.exe). The app finds your worlds, backs up affected saves, repairs them and checks the result automatically.

## Run it once

1. Exit Palworld and any Palworld server. Wait for Steam Cloud to finish syncing. Allow enough disk space for a full copy of each affected world, including its backup history.
2. Open **PalworldGuildRepair.exe** on the Windows account you use to play. No installation, Python, administrator access or save selection is needed. The first run needs internet access to get the save codec described below.
3. With one Steam account, the app starts automatically after **six seconds**. Click **Cancel** during the countdown to stop, or **Repair now** to skip the wait. If several Steam accounts have worlds here, choose yours first. The app processes **all local worlds for that account**.
4. Keep the game closed until results appear. Each world shows the number of Pals checked, how many links were restored and, if repaired, the backup location. **Needs attention** gives the reason a world could not be verified. Check that message before opening it in-game.

To test the fix, open the Monitoring Stand in your world. Pick a Pal that can do several jobs. Disable one job while leaving another enabled, close the stand and reopen it. Check that your change stuck. Set the jobs back as desired.

## What gets repaired

A world can contain a Pal's complete character record while its guild roster lacks the matching entry. The repair worked in-game for a world with that mismatch. Other causes of lost preferences may require a different fix.

- The app reads all the character records in `Level.sav`, including party members, Palbox Pals and base workers stored there. It compares each `PlayerUId` and `InstanceId` pair in `CharacterSaveParameterMap` with the guild's `individual_character_handle_ids` in `GroupSaveDataMap`.
- It appends only missing pairs and updates the roster count and enclosing lengths. It preserves existing IDs, Pal stats, ownership, work settings and roster order. It neither creates Pals nor sets jobs for you.
- It reverses the proposed edit in memory and checks the original bytes, verifies compression, copies the entire world folder and compares SHA-256 hashes. It checks again that the game is closed and the save has not changed before replacing only `Level.sav`. It then reopens the file and verifies the roster.
- If all Pals are already listed, it leaves the world alone. Running the app again will check the current data. No saved list of Pals or player IDs is used.

## Supported saves

**64-bit Windows on Intel or AMD, local Steam single-player, one player and one guild.** The app looks for active worlds here.

```text
%LOCALAPPDATA%\Pal\Saved\SaveGames\<Steam ID>\<world ID>\Level.sav
```

The world needs `LevelMeta.sav` and a `Players` folder with one matching player save. This version recognizes the `PlM1` container and the single-player layout checked by [guild_format.py](guild_format.py). The compressed file and uncompressed data each have a 256 MiB limit.

The app skips unfamiliar layouts, ambiguous owners, duplicate or unknown roster entries, and incomplete worlds. A skipped world does not prevent other eligible worlds from being repaired. Co-op, dedicated servers, Xbox/Game Pass and data kept separately from the world's character map are outside the supported scope. Nested game backups are excluded from discovery.

## Backups and recovery

Choose **Open backups** in the results window. Each changed world has a separate timestamped folder with a `SHA256.txt` manifest and a full copy under its original world ID.

```text
%USERPROFILE%\Documents\Palworld Guild Repair Backups\<timestamp and suffix>\<world ID>\
```

If verification after a write fails, **keep the game closed** and use the exact backup path in the message.

1. Close Palworld, wait for Steam sync to finish and exit Steam. Copy the current world folder to a separate safe location first.
2. Match the Steam account, world ID and repair time carefully. If you have not played since the repair, copy the backed-up `Level.sav` into that same active world folder, replacing the repaired file.
3. If you already played and want a full rollback, move the current world folder to a safe location outside `SaveGames` and copy the **entire** backed-up world folder back under the correct Steam account. This reverts progress since the backup. Avoid mixing files from different times.
4. Restart Steam. If it offers a sync conflict, check the dates and keep the local copy you just restored.

## Download, privacy and troubleshooting

The executable is unsigned. Download it from this project's [Releases](https://github.com/chrisgjewell1977-web/Palworld-Guild-Repair/releases) page. To compare the file with `SHA256SUMS.txt`, open PowerShell in the download folder and run `Get-FileHash .\PalworldGuildRepair.exe -Algorithm SHA256`.

The only network request the utility makes is to download the missing Windows compression library [ooz.pyd from PalEdit at a fixed revision](https://github.com/EternalWraith/PalEdit/blob/69bae8c5e24eb4f84a539673b06795ba2bf8d156/palworld_save_tools/lib/windows/ooz.pyd). It checks the SHA-256 hash before loading it on every run. This third-party library is cached separately from the executable. For offline use, place [the exact file](https://raw.githubusercontent.com/EternalWraith/PalEdit/69bae8c5e24eb4f84a539673b06795ba2bf8d156/palworld_save_tools/lib/windows/ooz.pyd) at `%LOCALAPPDATA%\PalworldGuildRepair\codec\ooz.pyd`. Its expected SHA-256 is `50186faf865775c32c267501b7430b8b67147e67cc5406bb28684c22cccbc7c0`.

- **Codec could not load** — Check the [Microsoft Visual C++ x64 runtime](https://aka.ms/vs/17/release/vc_redist.x64.exe). If the hash check failed, move the unexpected file out of the cache and relaunch to fetch the pinned copy.
- **No worlds found** — Check the Windows user and the Steam save location above. The app does not search unrelated drives or cloud storage.
- **Zero links restored** — All verified Pals already have entries. If preferences still reset, this tool has no further change to make. Check any world-specific error in the results.

Your saves, backups and results stay on your computer. Remove account numbers, local paths and world names from screenshots before sharing an issue. Please keep private saves out of public issues.

## Build and test

The Windows release was built with 64-bit CPython 3.14, Tk and PyInstaller. From the source directory in PowerShell, run the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
$env:BUILD_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
.\build.cmd
```

The build runs the tests first and writes `dist\PalworldGuildRepair.exe`. To run just the synthetic tests, use `python -B -m unittest discover -v`. They use temporary worlds and a test codec, require no game files or downloads, and never read your live saves. Running `app.py` directly starts the actual automatic repair.

This is an unofficial community utility. Keep your own backups of important worlds.
