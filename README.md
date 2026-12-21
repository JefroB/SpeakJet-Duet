# SpeakJet Duet

A two-voice vocal instrument for the SpeakJet Duet A0 board. You write two sung parts in a piano roll with lyrics, and the app sings them. **Software Preview** plays both voices through the computer's speakers, so you don't need the board or any SpeakJet chips to use it.

It runs on a Raspberry Pi 400, a Raspberry Pi 500 and Windows.

## Try the Beats tab

Open [Beats-Check.sjduet](docs/Beats-Check.sjduet) and press **Play** inside **Beats**. The example opens with two beatbox voices. Switch A to **Sing** and use the main **Play** button to hear the saved vocal part with B's rhythm. Each chip has one role for the song. Switching roles stops playback and keeps the other part for later.

- In a new song both voices sing. Switch either voice to **Beatbox** to get nine starter sounds. Click a step to place or clear a hit. Clicking another row in the same column moves that chip's hit.
- Try `P F`, `Fast P F` or `T S` in **Sound Builder**. Audition on either idle chip, then pick a beatbox voice and choose **Add as row**. Double-click an effect to append its code. Nicknames stay in the song.
- The line under a hit shows its estimated duration. **!** means late. **×** means playback skips the hit because it would be at least one sixteenth late. The step stays editable. Try a shorter sound or a faster speech Speed.
- Choose 16 or 32 steps. **Dup** makes an independent copy. The selected pattern repeats during song playback. The Beats tab has its own Play and Loop controls for hearing the pattern alone.

Software Preview and WAV files use approximate speech and effects. The [board check](docs/Beats-board-check.md) describes the timing examples. Saving uses version 2 of the song format. This version opens older songs, but earlier builds cannot open new saves. Use **Save As** to keep a version 1 copy.

- `src/speakjet_duet/`: the app (Python, Qt6)
- `scripts/`: Pi installer and launchers
- `hardware/`: A0 board KiCad files, Gerbers and BOM
- `reference/`: hardware pin contract and bring-up notes
- `SpeakJet_Duet_Desktop_App_Specification_v1.md`: full specification (see also `README.txt`)

---

## Install on a Raspberry Pi 400 (step by step)

These steps set up **Software Preview** only. They don't change any boot settings, Bluetooth or GPIO, so they're safe to run on the Pi you use every day.

### What you need

- A Raspberry Pi 400 running **Raspberry Pi OS (64-bit) with desktop**
- An internet connection
- Somewhere for the sound to come out: a TV or monitor with speakers over HDMI, or a USB sound card or USB speakers. **The Pi 400 has no headphone jack.**

### Step 1: Check that the OS is 64-bit

Open **Terminal** (the black `>_` icon in the top bar, or **Menu → Accessories → Terminal**) and type:

```bash
uname -m
```

It should print **`aarch64`**. If it prints `armv7l`, you have the 32-bit OS. Use **Raspberry Pi Imager** to install **Raspberry Pi OS (64-bit)** on the SD card and start again.

### Step 2: Update the Pi

```bash
sudo apt update
sudo apt full-upgrade -y
sudo reboot
```

The Pi restarts. Open Terminal again when the desktop comes back.

### Step 3: Download SpeakJet Duet

```bash
sudo apt install -y git
cd ~
git clone https://github.com/JefroB/SpeakJet-Duet.git
cd SpeakJet-Duet
```

This creates the folder `/home/<your-user>/SpeakJet-Duet`.

### Step 4: Run the installer

```bash
bash scripts/install_pi_preview.sh
```

This takes a few minutes. It asks for your password once to install the Qt6 libraries, then sets up a private Python environment in `SpeakJet-Duet/.venv`. When it finishes, it prints:

```
Qt binding: PyQt6
Software Preview installation complete!
```

### Step 5: Start the app

```bash
bash scripts/run_pi.sh
```

To open a song straight away, add the file name, for example:

```bash
bash scripts/run_pi.sh ~/Music/MySong.sjduet
```

### Step 6: Choose where the sound goes

Right-click the **speaker icon** in the top-right of the taskbar and choose your HDMI output or USB audio device. Then press **Play** in SpeakJet Duet. If you change the output while the app is open, restart the app.

### Step 7: The desktop icon

The installer in Step 4 puts a **SpeakJet Duet** icon on the desktop and adds the app to **Menu → Sound & Video**. Double-click the icon to start the app. If the Pi asks what to do with the file, choose **Execute**.

If the icon is missing, or you deleted it, run:

```bash
bash ~/SpeakJet-Duet/scripts/install_desktop_icon.sh
```

To take it off the desktop and out of the menu, run the same command with `--remove` on the end.

### Updating to the newest version later

```bash
cd ~/SpeakJet-Duet
git pull
bash scripts/install_pi_preview.sh
```

Your own `.sjduet` songs are safe as long as you save them **outside** the `SpeakJet-Duet` folder (for example in `~/Music`).

### Troubleshooting

| Problem | Fix |
|---|---|
| `Qt6 could not be loaded` at the end of the installer | Run `sudo apt install -y python3-pyqt6 python3-pyqt6.qtmultimedia`, then run the installer again. |
| The app opens but there's no sound | Check the speaker icon in the taskbar (Step 6) and that the TV/monitor volume is up. Restart the app after changing the output. |
| Live MIDI keyboard isn't listed | Plug it in before you start the app. If it still doesn't appear, run `sudo apt install -y python3-rtmidi`. |
| `numpy` or `scipy` fails to install | You're probably on the 32-bit OS. See Step 1. |
| Want to start over | `rm -rf ~/SpeakJet-Duet/.venv`, then run Step 4 again. |

### Sing on the SpeakJet Duet board

The app can drive the A0 board's two SpeakJet chips directly: Play sings the song on the board's two outputs (voice A on J3, voice B on J4), the LEDs light while each voice sings, and a keyboard on the board's DIN MIDI input plays the voices live.

**One-time Pi setup (Pi 400).** Run `sudo raspi-config` → Interface Options → Serial Port, answer **No** to the login shell and **Yes** to the serial hardware. Then add these lines under `[all]` in `/boot/firmware/config.txt` and reboot:

```ini
enable_uart=1
dtoverlay=disable-bt
dtoverlay=uart3
dtoverlay=uart5
```

`disable-bt` turns off the Pi 400's onboard Bluetooth to free the UART voice A uses. (Older guides also say to disable `hciuart.service`; current Raspberry Pi OS doesn't have it, so skip that.) On a Pi 500 use `dtoverlay=uart0-pi5`, `uart2-pi5` and `uart4-pi5` instead; see `reference/Pi500_Bringup.md`.

**In the app:**

1. Open the **Setup** tab. In **SpeakJet Duet Board**, press **Detect Ports**. On a Pi 400 it picks voice A = UART0, voice B = UART5 and DIN MIDI = UART3 (each port is labelled in the list).
2. Press **Say Ready** next to each voice. You should hear "Ready" from that voice's jack.
3. Press **Connect**. The output switches to **Hardware — SpeakJet Duet board**.
4. Press **Play**. **Stop** clears whatever both chips still have queued, so they go quiet after the sound they're making. **Reset Voices** (or Esc) pulses the board's reset line instead: it cuts the sound at once, but the chips then say "Ready".

The app remembers these settings, the audio output, the MIDI keyboard and the output mode. If the board was connected when you closed the app, it reconnects on its own next time. Press **Disconnect** before closing if you don't want that.

**If the timing is off.** The chips' real sound lengths can differ from the app's built-in table. If the board sings ahead of the beat or clips word endings, raise **Chip timing** (e.g. 1.15). If words run late, lower it (e.g. 0.9). Then Disconnect and Connect again.

| Problem | Fix |
|---|---|
| "pyserial is not installed" | `sudo apt install -y python3-serial`, then restart the app. |
| A voice port won't open ("Permission denied" or "busy") | Close any other program using it (for example `speakjet_ready.py`). Your user must be in the `dialout` group (the default Pi user is). |
| **Detect Ports** finds nothing | The UART lines above aren't in `config.txt`, or you haven't rebooted. |
| LEDs never light | Untick and re-tick **Use LEDs and reset line**, then Connect again. Check `pinctrl set 22 op dh` lights the voice A LED from a terminal. |
| Voice A sounds wrong (slow, garbled or silent) | Close the app and run `bash scripts/check_serial.sh`. It prints one OK or PROBLEM line per check, with the fix for each problem. |

---

## Windows

Install Python 3.11 or newer, then in the project folder run:

```bat
py -m pip install -e .[pyside6]
scripts\run_windows.bat
```

## Running the tests

```bash
pip install -e ".[dev]"
python -m pytest
```
