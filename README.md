# XInput Recorder

Record and replay controller inputs for testing and input workflows. **Tested and working on IW4x.**

---

## Prerequisites

### System Requirements
- Windows 10 or later (64-bit)
- Administrator privileges
- Python 3.8+
- Wired XInput-compatible controller (Xbox, Elite, or compatible gamepad)

### Required Drivers
- **ViGEmBus** - Virtual gamepad emulation  
  Download: https://github.com/nefarius/ViGEmBus/releases
  - Install the setup executable, reboot

- **HidHide** (optional) - Hides physical controller during playback  
  Download: https://github.com/nefarius/HidHide/releases
  - Install the setup executable, reboot
  - **Alternative**: Skip HidHide and just unplug your physical controller during playback

### Python Dependencies
```
eel
vgamepad
keyboard
```

---

## Installation

### 1. Install Drivers
- Download and install ViGEmBus from the link above
- (Optional) Download and install HidHide, or plan to manually unplug your controller during playback
- Reboot after installation

### 2. Clone Repository
```bash
git clone https://github.com/[your-username]/xinput-recorder-tool.git
cd xinput-recorder-tool
```

### 3. Install Python

Ensure Python 3.8+ is installed. Download from https://www.python.org/downloads/

Verify installation:
```bash
python --version
```

### 4. Install Python Dependencies

From the repo directory:
```bash
pip install -r requirements.txt
```

This installs:
- `eel` - GUI framework
- `vgamepad` - Virtual controller integration
- `keyboard` - Global hotkey support

### 5. Run
```bash
python main.py
```

---

## Quick Start

1. **Connect your controller**
2. **Launch the GUI** (`python main.py`)
3. **Record**: Press NumPad1 or click "START RECORDING" → do your inputs → press NumPad1 again to end
4. **Playback**: Select a recording file, unplug controller (or let HidHide hide it), then press NumPad3 or click "START PLAYBACK"
5. **Loop**: Configure loop settings, press NumPad4 or click "START LOOP"

---

## Architecture Overview

**How Recording Works:**
- Listens for your physical controller input
- Captures each button press, stick movement, and trigger pull with exact timestamp
- Saves everything to a file

**How Playback Works:**
- Reads the saved file
- Creates a virtual "fake" controller that games see as a real one
- Feeds your recorded inputs into the game at the exact same timing
- (Optional) Hides your physical controller so the game doesn't get confused

**Display Screen:**
- Shows live controller state in the GUI
- Updates 30 times per second
- Runs separately from recording/playback so nothing interferes

---

## Usage Examples

### Record a Session
```
1. Launch GUI
2. Plug in your controller
3. Click "START RECORDING" or press NumPad1
4. Play normally (make inputs you want to save)
5. Click "STOP RECORDING" or press NumPad1 again to end
6. File auto-saves to ~/IW4xRecordings/
```

### Scrap a Recording
```
After recording, if you don't like the session:
- Click "SCRAP" or press NumPad2
- Discards the recording immediately without saving
- Useful for quick iteration — record, test, scrap if bad, record again
```

### Play Back a Recording
```
1. Launch GUI
2. Select a recording from the list (or click "BROWSE...")
3. Either:
   - Unplug your physical controller, OR
   - Keep it plugged and let HidHide hide it automatically
4. Click "START PLAYBACK" or press NumPad3
5. Game receives your recorded input through the virtual controller
```

### Loop Playback
```
1. Select a recording
2. Set how many times to repeat (or check "INFINITE")
3. Set wait time between replays (milliseconds)
4. Click "START LOOP" or press NumPad4
5. Recording plays repeatedly with automatic intervals
```

### Ideal Workflow with NumPad Hotkeys

Fast iteration loop without touching the GUI:

```
NumPad1  →  Start recording
(do inputs)
NumPad1  →  Stop recording
NumPad2  →  Bad take? Scrap it immediately
NumPad1  →  Record again
NumPad1  →  Stop
(satisfied with recording)
NumPad3  →  Play back single session
NumPad4  →  Loop playback N times
```

This lets you iterate quickly: **record → test → scrap or keep → playback**, all from your keyboard.

---

## Troubleshooting

### "Virtual controller not created"
- Ensure ViGEmBus is installed and system is rebooted
- Run as Administrator

### Game sees both real and virtual controller
- If HidHide is installed, ensure it's active
- If not using HidHide, physically unplug your controller before playback

### Recording not showing in playback tab
- Check your recordings folder: `%USERPROFILE%\IW4xRecordings\`
- Click "REFRESH" to rescan
- Make sure files end with `.bin`

### Playback feels choppy or delayed
- Close background programs (Discord, OBS, Chrome, etc.)
- Set Windows power plan to "High Performance"
- Ensure your controller is physically unplugged (not just hidden) if not using HidHide

### Global hotkeys (NumPad) not responding
- Run as Administrator
- Try clicking the buttons in the GUI directly instead
- Some keyboards map NumPad differently

---

## ⚠️ Anti-Cheat Notice

This tool uses input emulation. **Anti-cheat systems may detect or flag this behavior in online games.** Use only for testing and singleplayer sessions. Tested and confirmed working on **IW4x**.
