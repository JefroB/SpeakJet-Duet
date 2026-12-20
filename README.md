# SpeakJet Duet

A two-voice vocal instrument for the SpeakJet Duet A0 board. You write two sung parts in a piano roll with lyrics, and the app sings them. **Software Preview** plays both voices through the computer's speakers, so you don't need the board or any SpeakJet chips to use it.

It runs on a Raspberry Pi 400, a Raspberry Pi 500 and Windows.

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

### Step 7 (optional): Add SpeakJet Duet to the main menu

Paste this whole block into Terminal:

```bash
mkdir -p ~/.local/share/applications
cat > ~/.local/share/applications/speakjet-duet.desktop <<EOF
[Desktop Entry]
Type=Application
Name=SpeakJet Duet
Comment=Two-voice SpeakJet vocal instrument
Exec=bash $HOME/SpeakJet-Duet/scripts/run_pi.sh
Path=$HOME/SpeakJet-Duet
Icon=audio-x-generic
Terminal=false
Categories=AudioVideo;Audio;
EOF
```

**SpeakJet Duet** then appears under **Menu → Sound & Video**.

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

### About the SpeakJet Duet board

You don't need the board for any of the steps above. Software Preview only approximates the real chips: its sound and timing are close, not exact. Driving the A0 board from a Pi 400 needs a different hardware profile (Bluetooth turned off to free UART0). That isn't covered here and still needs bench validation. See `reference/Hardware_Contract_A0.json` and `reference/Pi500_Bringup.md`.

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
