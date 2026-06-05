"""
IW4x Tactical Input Engine
Eel-based Python backend — bridges HTML/CSS/JS frontend to recording/playback logic.
"""

import eel
import threading
import time
import struct
import logging
import mmap
import sys
import os
from pathlib import Path
from datetime import datetime
from ctypes import windll, c_ushort, c_ubyte, c_short, c_ulong, Structure, byref
from typing import Optional

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("iw4x_gui.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("IW4xMain")

# ---------------------------------------------------------------------------
# Global hotkeys
# ---------------------------------------------------------------------------
try:
    import keyboard
    KEYBOARD_AVAILABLE = True
except ImportError:
    KEYBOARD_AVAILABLE = False
    logger.warning("keyboard library not available — global hotkeys disabled")

# ---------------------------------------------------------------------------
# Resolve base path for PyInstaller compatibility
# ---------------------------------------------------------------------------
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys._MEIPASS)
else:
    BASE_DIR = Path(__file__).parent

WEB_DIR = BASE_DIR / 'web'

# ---------------------------------------------------------------------------
# XInput structs for controller display polling (read-only, display only)
# ---------------------------------------------------------------------------
class XINPUT_GAMEPAD(Structure):
    _fields_ = [
        ('wButtons',      c_ushort),
        ('bLeftTrigger',  c_ubyte),
        ('bRightTrigger', c_ubyte),
        ('sThumbLX',      c_short),
        ('sThumbLY',      c_short),
        ('sThumbRX',      c_short),
        ('sThumbRY',      c_short),
    ]

class XINPUT_STATE(Structure):
    _fields_ = [
        ('dwPacketNumber', c_ulong),
        ('Gamepad',        XINPUT_GAMEPAD),
    ]

_xinput = windll.xinput1_4

# ---------------------------------------------------------------------------
# HidHide
# ---------------------------------------------------------------------------
try:
    import hidhide
    HIDHIDE_AVAILABLE = hidhide.is_available()
except ImportError:
    HIDHIDE_AVAILABLE = False
    hidhide = None

PHYSICAL_CONTROLLER_IDS = [
    "USB\\VID_045E&PID_02FF&IG_00\\00&00&0000447009AA8B1C",
    "HID\\VID_045E&PID_02FF&IG_00\\8&2B3A3BC&2&0000",
    "HID\\VID_045E&PID_02FF&IG_00\\8&2278772E&2&0000",
]
PYTHON_EXE_PATH = sys.executable

# ---------------------------------------------------------------------------
# Core imports
# ---------------------------------------------------------------------------
try:
    from raw_recorder import RawRecorder
except ImportError:
    raise ImportError("raw_recorder.py not found — place it alongside main.py")

try:
    from raw_player import RawPlayer
    PLAYER_AVAILABLE = True
except ImportError:
    PLAYER_AVAILABLE = False
    RawPlayer = None

# ---------------------------------------------------------------------------
# Shared memory (proxy DLL compatibility — kept as-is)
# ---------------------------------------------------------------------------
def _create_shared_memory():
    try:
        mode_mmap   = mmap.mmap(-1, 4,   "Local\\IW4xXInputMode")
        state_mmap  = mmap.mmap(-1, 20,  "Local\\IW4xVirtualState")
        mode_mmap.seek(0); mode_mmap.write(struct.pack('I', 0))
        logger.info("Shared memory created")
        return mode_mmap, state_mmap
    except Exception as e:
        logger.error(f"Shared memory failed: {e}")
        return None, None

def _set_proxy_mode(mode_mmap, mode: int):
    if mode_mmap:
        try:
            mode_mmap.seek(0)
            mode_mmap.write(struct.pack('I', mode))
        except Exception:
            pass

def _write_virtual_state(state_mmap, lx, ly, rx, ry, lt, rt, buttons, packet):
    if state_mmap:
        try:
            state_mmap.seek(0)
            state_mmap.write(struct.pack('<I', packet))
            state_mmap.write(struct.pack('<HBBhhhh', buttons, lt, rt, lx, ly, rx, ry))
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Application state
# ---------------------------------------------------------------------------
class AppState:
    def __init__(self):
        self.recorder: Optional[RawRecorder] = None
        self.player: Optional[RawPlayer]     = None
        self.recording_thread: Optional[threading.Thread] = None
        self.playback_thread:  Optional[threading.Thread] = None
        self.display_thread:   Optional[threading.Thread] = None

        self.is_recording = False
        self.is_playing   = False
        self.display_running = False

        self.virtual_gamepad         = None
        self.virtual_controller_active = False

        self.current_recording_file: Optional[Path] = None
        self.recording_dir = Path.home() / "IW4xRecordings"
        self.auto_save = True
        self.scrapped = False

        self.mode_mmap, self.state_mmap = _create_shared_memory()
        self.packet_counter = 0

        # Thread-safe synchronization for GUI updates (playback only)
        self.playback_index = 0
        self.playback_total = 0

        # Loop playback state
        self.is_looping              = False
        self.loop_count              = 3
        self.loop_infinite           = False
        self.loop_interval_ms        = 1000
        self.loop_current_iteration  = 0
        self.loop_file: Optional[Path] = None
        self.loop_thread: Optional[threading.Thread] = None

        # Ensure recordings directory exists
        self.recording_dir.mkdir(parents=True, exist_ok=True)

state = AppState()

# ---------------------------------------------------------------------------
# Virtual controller lifecycle
# ---------------------------------------------------------------------------
def _create_virtual_controller() -> bool:
    if state.virtual_controller_active:
        return True
    state.virtual_controller_active = True
    try:
        from vgamepad import VX360Gamepad
        state.virtual_gamepad = VX360Gamepad()
        state.virtual_gamepad.reset()
        state.virtual_gamepad.update()
        logger.info("Virtual controller created")
        return True
    except Exception as e:
        logger.error(f"Virtual controller creation failed: {e}")
        state.virtual_gamepad = None
        state.virtual_controller_active = False
        return False

def _destroy_virtual_controller():
    if not state.virtual_controller_active:
        return
    if state.virtual_gamepad:
        try:
            from vgamepad.win import vigem_client as vcli
            vcli.vigem_target_remove(
                state.virtual_gamepad.vbus._busp,
                state.virtual_gamepad._devicep
            )
        except Exception as e:
            logger.error(f"ViGEm explicit teardown failed: {e}")
        state.virtual_gamepad = None
        state.virtual_controller_active = False
        import gc; gc.collect()
        time.sleep(0.2)
        logger.info("Virtual controller destroyed")

def _set_playback_mode(enable: bool):
    if enable:
        if HIDHIDE_AVAILABLE:
            try:
                hidhide.hide_physical(PHYSICAL_CONTROLLER_IDS, PYTHON_EXE_PATH)
                time.sleep(0.3)
            except Exception as e:
                logger.error(f"HidHide hide failed: {e}")
        if not state.virtual_controller_active:
            if not _create_virtual_controller():
                if HIDHIDE_AVAILABLE:
                    try:
                        hidhide.reveal_physical(PHYSICAL_CONTROLLER_IDS, PYTHON_EXE_PATH)
                    except Exception as e:
                        logger.error(f"HidHide reveal (revert) failed: {e}")
                return False
        _set_proxy_mode(state.mode_mmap, 1)
        return True
    else:
        _destroy_virtual_controller()
        _set_proxy_mode(state.mode_mmap, 0)
        if HIDHIDE_AVAILABLE:
            try:
                hidhide.reveal_physical(PHYSICAL_CONTROLLER_IDS, PYTHON_EXE_PATH)
            except Exception as e:
                logger.error(f"HidHide reveal failed: {e}")
        return True

# ---------------------------------------------------------------------------
# Controller display poll thread (30Hz, read-only, display only)
# Completely isolated from recording and playback threads.
# ---------------------------------------------------------------------------
def _controller_display_loop():
    """
    Polls XInput at 30Hz for display purposes only.
    Pushes live data to the JS scope via eel only when state has changed.
    Does NOT share state with the recorder or player.
    """
    DISPLAY_INTERVAL = 1.0 / 30.0
    display_state = XINPUT_STATE()

    # Previous frame values for delta-diff — only push to JS when something changed
    _prev = {
        'lx': None, 'ly': None, 'rx': None, 'ry': None,
        'lt': None, 'rt': None, 'buttons': None,
        'connected': None, 'recording': None, 'playing': None,
        'samples': None, 'duration': None,
    }

    while state.display_running:
        loop_start = time.perf_counter()

        connected = False
        lx = ly = rx = ry = lt = rt = buttons = 0
        
        try:
            for slot in range(4):
                result = _xinput.XInputGetState(slot, byref(display_state))
                if result == 0:
                    gp = display_state.Gamepad
                    lx = int(gp.sThumbLX)
                    ly = int(gp.sThumbLY)
                    rx = int(gp.sThumbRX)
                    ry = int(gp.sThumbRY)
                    lt = int(gp.bLeftTrigger)
                    rt = int(gp.bRightTrigger)
                    buttons = int(gp.wButtons)
                    connected = True
                    break
        except Exception as e:
            logger.error(f"XInput poll failed: {e}")
            connected = False

        # Gather recording stats if active (thread-safe access)
        samples = 0
        duration = 0.0
        size_kb = 0.0
        recording = state.is_recording
        
        if recording and state.recorder:
            try:
                with state.recorder.lock:
                    samples = state.recorder.sample_count
                    if samples > 0 and state.recorder.samples:
                        elapsed_us = state.recorder.samples[-1]['time_us']
                        duration = elapsed_us / 1_000_000
                        size_kb = (samples * 20) / 1024
            except Exception:
                pass

        # Delta-diff: only push if something actually changed
        cur = {
            'lx': lx, 'ly': ly, 'rx': rx, 'ry': ry,
            'lt': lt, 'rt': rt, 'buttons': buttons,
            'connected': connected, 'recording': recording,
            'playing': state.is_playing, 'samples': samples,
            'duration': round(duration, 2),
        }
        changed = any(cur[k] != _prev[k] for k in cur)

        if changed:
            _prev.update(cur)
            try:
                eel.update_display({
                    'lx': lx,
                    'ly': ly,
                    'rx': rx,
                    'ry': ry,
                    'lt': lt,
                    'rt': rt,
                    'buttons': buttons,
                    'connected': connected,
                    'recording': recording,
                    'playing': state.is_playing,
                    'samples': samples,
                    'duration': duration,
                    'size_kb': size_kb
                })()
            except Exception:
                pass

        # Push playback progress (always, since percent changes every frame)
        if state.is_playing and state.playback_total > 0:
            percent = (state.playback_index / state.playback_total) * 100
            try:
                eel.update_playback_status(True, percent, state.playback_total)()
            except Exception:
                pass

        elapsed = time.perf_counter() - loop_start
        sleep_time = DISPLAY_INTERVAL - elapsed
        if sleep_time > 0:
            time.sleep(sleep_time)

# ---------------------------------------------------------------------------
# Playback cleanup (unified teardown path)
# ---------------------------------------------------------------------------
def _cleanup_playback():
    """Single source of truth for playback teardown - ensures GUI updates consistently"""
    if state.player and state.player.gamepad:
        state.player.gamepad.reset()
        state.player.gamepad.update()
        state.player.gamepad = None
        if hasattr(state.player, '_gamepad'):
            state.player._gamepad = None
    state.player = None

    # When inside a loop session the loop thread owns the virtual controller
    # lifecycle — skip full teardown so the device stays alive between iterations.
    if not state.is_looping:
        _set_playback_mode(False)

    state.is_playing = False
    state.playback_index = 0
    state.playback_total = 0

    try:
        eel.update_playback_status(False, 100, 0)()
        # Let the loop thread fire on_loop_finished instead of per-iteration finished events
        if not state.is_looping:
            eel.on_playback_finished()()
    except Exception:
        pass

    logger.info("Playback cleanup complete")

# ---------------------------------------------------------------------------
# Playback loop (runs on dedicated thread)
# ---------------------------------------------------------------------------
def _playback_loop():
    player  = state.player
    samples = player.samples
    total   = len(samples)

    start_ns   = time.perf_counter_ns()
    first_time = samples[0]['time_us']
    target_times = [start_ns + ((s['time_us'] - first_time) * 1000) for s in samples]

    state.packet_counter = 0
    state.playback_total = total
    state.playback_index = 0

    # Sleep granularity on Windows is ~500µs after timeBeginPeriod(1).
    # We sleep until 800µs before the target, then busy-spin the remainder.
    # This drops CPU from ~99% to ~5-15% while preserving sub-millisecond accuracy.
    _SPIN_GUARD_NS = 800_000  # 0.8 ms

    for i, sample in enumerate(samples):
        if not state.is_playing:
            break

        # Update shared progress counter for GUI
        state.playback_index = i

        # Sleep until close to the target, then spin the final stretch
        target = target_times[i]
        slack_ns = target - time.perf_counter_ns() - _SPIN_GUARD_NS
        if slack_ns > 0:
            time.sleep(slack_ns / 1_000_000_000)
        while time.perf_counter_ns() < target:
            pass

        # Write to virtual gamepad
        player.gamepad.left_joystick(sample['lx'], sample['ly'])
        player.gamepad.right_joystick(sample['rx'], sample['ry'])
        player.gamepad.left_trigger(sample['lt'])
        player.gamepad.right_trigger(sample['rt'])
        player._update_buttons(sample['buttons'])
        player.gamepad.update()

        # Write to shared memory
        state.packet_counter += 1
        _write_virtual_state(
            state.state_mmap,
            sample['lx'], sample['ly'],
            sample['rx'], sample['ry'],
            sample['lt'], sample['rt'],
            sample['buttons'], state.packet_counter
        )

    # Cleanup after playback ends (natural finish or early stop)
    _cleanup_playback()
    logger.info("Playback complete")

# ---------------------------------------------------------------------------
# Eel-exposed API
# ---------------------------------------------------------------------------

@eel.expose
def toggle_recording():
    """Start or stop recording."""
    if state.is_recording:
        return stop_recording()
    return start_recording()

@eel.expose
def start_recording():
    if state.is_playing:
        return {'ok': False, 'error': 'Cannot record during playback'}
    if state.is_recording:
        return {'ok': False, 'error': 'Already recording'}

    state.recorder = RawRecorder()
    state.is_recording = True
    state.scrapped = False
    logger.info("Starting recording")

    # Emit immediate state change to GUI
    try:
        eel.on_recording_started()()
    except Exception:
        pass

    def _record():
        state.recorder.start()
        # Auto-save after stop — skip if scrapped
        if state.auto_save and not state.scrapped:
            with state.recorder.lock:
                if state.recorder.samples:
                    filename = state.recording_dir / f"raw_recording_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bin"
                    state.recorder.save(str(filename))
                    state.current_recording_file = filename
                    state.loop_file = filename  # new recording becomes the NumPad4 target
                    logger.info(f"Auto-saved recording to {filename}")
                    try:
                        eel.on_recording_saved(str(filename.name))()
                    except Exception:
                        pass
        state.is_recording = False
        with state.recorder.lock:
            sample_count = len(state.recorder.samples) if state.recorder else 0
        try:
            eel.on_recording_stopped(sample_count)()
        except Exception:
            pass

    state.recording_thread = threading.Thread(target=_record, daemon=True)
    state.recording_thread.start()
    return {'ok': True, 'recording': True}

@eel.expose
def stop_recording():
    if not state.is_recording or not state.recorder:
        return {'ok': False, 'error': 'Not recording'}
    state.recorder.recording = False
    state.is_recording = False
    logger.info("Stopping recording")
    return {'ok': True, 'recording': False}

@eel.expose
def scrap_recording():
    """Discard the current or most recent recording."""
    if state.is_recording and state.recorder:
        state.scrapped = True          # block auto-save in _record thread
        state.recorder.recording = False
        state.is_recording = False
        with state.recorder.lock:
            state.recorder.samples = []  # clear in-memory buffer immediately
        logger.info("Scrapped active recording buffer")
        return {'ok': True, 'scrapped': None}

    # Not currently recording — delete most recent saved file if it exists
    if state.current_recording_file and state.current_recording_file.exists():
        try:
            state.current_recording_file.unlink()
            name = state.current_recording_file.name
            state.current_recording_file = None
            logger.info(f"Scrapped recording: {name}")
            return {'ok': True, 'scrapped': name}
        except Exception as e:
            return {'ok': False, 'error': str(e)}
    return {'ok': True, 'scrapped': None}

@eel.expose
def get_recordings():
    """Return list of recordings in the recording directory."""
    try:
        recordings = []
        for f in sorted(state.recording_dir.glob("*.bin"), key=lambda x: x.stat().st_mtime, reverse=True):
            size = f.stat().st_size
            samples = (size - 12) // 20 if size > 12 else 0
            duration = 0.0
            if samples > 1:
                try:
                    with open(f, 'rb') as fh:
                        fh.read(12)  # skip header
                        first = struct.unpack('<Q', fh.read(8))[0]
                        fh.seek(12 + (samples - 1) * 20)
                        last = struct.unpack('<Q', fh.read(8))[0]
                        duration = (last - first) / 1_000_000
                except Exception:
                    pass
            recordings.append({
                'name':     f.name,
                'path':     str(f),
                'samples':  samples,
                'duration': round(duration, 2),
                'size_kb':  round(size / 1024, 1),
            })
        return {'ok': True, 'recordings': recordings}
    except Exception as e:
        return {'ok': False, 'error': str(e), 'recordings': []}

@eel.expose
def load_recording(filepath):
    """Load a recording file ready for playback. Returns metadata."""
    try:
        f = Path(filepath)
        if not f.exists():
            return {'ok': False, 'error': 'File not found'}
        size = f.stat().st_size
        samples = (size - 12) // 20 if size > 12 else 0
        duration = 0.0
        if samples > 1:
            with open(f, 'rb') as fh:
                fh.read(12)
                first = struct.unpack('<Q', fh.read(8))[0]
                fh.seek(12 + (samples - 1) * 20)
                last = struct.unpack('<Q', fh.read(8))[0]
                duration = (last - first) / 1_000_000
        state.current_recording_file = f
        return {
            'ok':       True,
            'name':     f.name,
            'path':     str(f),
            'samples':  samples,
            'duration': round(duration, 2),
            'size_kb':  round(size / 1024, 1),
        }
    except Exception as e:
        return {'ok': False, 'error': str(e)}

@eel.expose
def start_playback(filepath=None):
    """Start playback of a recording."""
    if state.is_recording:
        return {'ok': False, 'error': 'Cannot play during recording'}
    if state.is_playing:
        return {'ok': False, 'error': 'Already playing'}
    if not PLAYER_AVAILABLE:
        return {'ok': False, 'error': 'raw_player.py not available'}

    target = Path(filepath) if filepath else state.current_recording_file
    if not target or not target.exists():
        return {'ok': False, 'error': 'No recording file selected'}

    if not _set_playback_mode(True):
        return {'ok': False, 'error': 'Failed to enter playback mode'}

    state.player = RawPlayer()
    state.player.gamepad = state.virtual_gamepad
    if hasattr(state.player, '_gamepad'):
        state.player._gamepad = state.virtual_gamepad

    if not state.player.load(str(target)):
        _set_playback_mode(False)
        return {'ok': False, 'error': 'Failed to load recording'}

    state.is_playing = True
    state.playback_thread = threading.Thread(target=_playback_loop, daemon=True)
    state.playback_thread.start()

    logger.info(f"Starting playback: {target.name}")
    return {'ok': True, 'playing': True, 'file': target.name}

@eel.expose
def stop_playback():
    """Stop playback immediately."""
    if not state.is_playing:
        return {'ok': False, 'error': 'Not playing'}

    state.is_playing = False
    _cleanup_playback()
    logger.info("Playback stopped by user")
    return {'ok': True, 'playing': False}

@eel.expose
def get_status():
    """Return current application state."""
    return {
        'is_recording':  state.is_recording,
        'is_playing':    state.is_playing,
        'hidhide':       HIDHIDE_AVAILABLE,
        'player_ready':  PLAYER_AVAILABLE,
        'recording_dir': str(state.recording_dir),
        'auto_save':     state.auto_save,
    }

@eel.expose
def set_recording_dir(path):
    """Change the recordings directory."""
    try:
        p = Path(path)
        p.mkdir(parents=True, exist_ok=True)
        state.recording_dir = p
        return {'ok': True, 'path': str(p)}
    except Exception as e:
        return {'ok': False, 'error': str(e)}

@eel.expose
def set_auto_save(enabled):
    state.auto_save = bool(enabled)
    return {'ok': True, 'auto_save': state.auto_save}

@eel.expose
def browse_file():
    """Open a file dialog and return selected .bin file path."""
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.wm_attributes('-topmost', True)
    path = filedialog.askopenfilename(
        title="Select Recording",
        filetypes=[("Binary recordings", "*.bin"), ("All files", "*.*")],
        initialdir=str(state.recording_dir)
    )
    root.destroy()
    if path:
        return load_recording(path)
    return {'ok': False, 'error': 'No file selected'}

@eel.expose
def set_active_file(path):
    """Called by JS whenever the user selects a file (list click or browse).
    Keeps state.current_recording_file and state.loop_file in sync so the
    NumPad4 hotkey always has a valid target even before the first loop run."""
    try:
        p = Path(path)
        if not p.exists():
            return {'ok': False, 'error': 'File not found'}
        state.current_recording_file = p
        state.loop_file = p
        return {'ok': True}
    except Exception as e:
        return {'ok': False, 'error': str(e)}

@eel.expose
def get_controller_slot():
    """Return which XInput slot the physical controller is on."""
    s = XINPUT_STATE()
    for i in range(4):
        if _xinput.XInputGetState(i, byref(s)) == 0:
            return {'ok': True, 'slot': i, 'connected': True}
    return {'ok': True, 'slot': -1, 'connected': False}

# ---------------------------------------------------------------------------
# Cleanup on window close
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Loop playback thread — manages repeated playback with interval spacing.
# The virtual controller is created once and kept alive across all iterations;
# _cleanup_playback skips teardown while state.is_looping is True.
# ---------------------------------------------------------------------------
def _loop_playback_thread():
    filepath     = state.loop_file
    count        = state.loop_count
    infinite     = state.loop_infinite
    interval_ms  = state.loop_interval_ms

    if not filepath or not Path(filepath).exists():
        state.is_looping = False
        try:
            eel.on_loop_finished()()
        except Exception:
            pass
        return

    # Set up virtual controller once for the entire loop session
    if not _set_playback_mode(True):
        state.is_looping = False
        try:
            eel.on_loop_finished()()
        except Exception:
            pass
        return

    iteration = 0
    while state.is_looping and (infinite or iteration < count):
        state.loop_current_iteration = iteration + 1
        total_display = -1 if infinite else count

        try:
            eel.update_loop_status(True, iteration + 1, total_display)()
        except Exception:
            pass

        logger.info(
            f"Loop iteration {iteration + 1}" +
            (f"/{count}" if not infinite else " (infinite)")
        )

        if not PLAYER_AVAILABLE:
            logger.error("Loop: RawPlayer not available")
            break

        # Create a fresh player instance for this iteration
        state.player = RawPlayer()
        state.player.gamepad = state.virtual_gamepad

        if not state.player.load(str(filepath)):
            logger.error(f"Loop: failed to load {filepath}")
            break

        state.is_playing = True
        state.playback_thread = threading.Thread(target=_playback_loop, daemon=True)
        state.playback_thread.start()

        # Wait for this iteration to complete naturally or be cancelled
        while state.is_playing and state.is_looping:
            time.sleep(0.05)

        if not state.is_looping:
            break

        iteration += 1

        # Interval sleep — skip after the final iteration
        if infinite or iteration < count:
            elapsed_ms = 0
            step_ms    = 50
            while elapsed_ms < interval_ms and state.is_looping:
                time.sleep(step_ms / 1000.0)
                elapsed_ms += step_ms

    # Full teardown — now that the session is over, disable virtual controller
    state.is_looping = False
    _set_playback_mode(False)
    state.is_playing = False
    state.playback_index = 0
    state.playback_total = 0

    try:
        eel.update_loop_status(False, 0, 0)()
        eel.on_loop_finished()()
        eel.update_playback_status(False, 0, 0)()
    except Exception:
        pass

    logger.info("Loop sequence finished")


@eel.expose
def set_loop_settings(count, infinite, interval_ms):
    """Update loop configuration from the UI."""
    state.loop_count       = max(1, int(count))
    state.loop_infinite    = bool(infinite)
    state.loop_interval_ms = max(0, int(interval_ms))
    return {'ok': True}


@eel.expose
def start_loop_playback(filepath=None):
    """Start the loop playback session."""
    if state.is_recording:
        return {'ok': False, 'error': 'Cannot loop during recording'}
    if state.is_looping:
        return {'ok': False, 'error': 'Already looping'}
    if state.is_playing:
        return {'ok': False, 'error': 'Stop current playback before starting loop'}
    if not PLAYER_AVAILABLE:
        return {'ok': False, 'error': 'raw_player.py not available'}

    target = Path(filepath) if filepath else state.current_recording_file
    if not target or not target.exists():
        return {'ok': False, 'error': 'No recording file selected'}

    state.loop_file              = target
    state.is_looping             = True
    state.loop_current_iteration = 0

    state.loop_thread = threading.Thread(target=_loop_playback_thread, daemon=True)
    state.loop_thread.start()

    label = f"count={state.loop_count}" if not state.loop_infinite else "count=∞"
    logger.info(f"Loop started: {target.name}, {label}, interval={state.loop_interval_ms}ms")
    return {'ok': True}


@eel.expose
def stop_loop_playback():
    """Stop the loop session immediately."""
    if not state.is_looping:
        return {'ok': False, 'error': 'Not looping'}

    # Mark loop as done first so _cleanup_playback sees is_looping=False
    # and performs full teardown when the current iteration finishes.
    state.is_looping = False

    # If a playback iteration is in progress, stop it via the clean path
    if state.is_playing:
        stop_playback()

    logger.info("Loop stopped by user")
    return {'ok': True}


def _on_close(page, sockets):
    logger.info("Shutting down")
    _unregister_hotkeys()
    state.display_running = False

    if state.is_looping:
        state.is_looping = False

    if state.is_recording and state.recorder:
        state.recorder.recording = False

    if state.is_playing:
        state.is_playing = False
        if state.player and state.player.gamepad:
            state.player.gamepad.reset()
            state.player.gamepad.update()

    _set_playback_mode(False)

    if state.mode_mmap:
        try: state.mode_mmap.close()
        except Exception: pass
    if state.state_mmap:
        try: state.state_mmap.close()
        except Exception: pass

    import os
    os._exit(0)

# ---------------------------------------------------------------------------
# Global hotkey handlers
# ---------------------------------------------------------------------------
def _hotkey_record():
    """NumPad1 — toggle recording from any window."""
    if state.is_recording:
        stop_recording()
    else:
        start_recording()

def _hotkey_scrap():
    """NumPad2 — scrap last recording from any window."""
    scrap_recording()

def _hotkey_playback():
    """NumPad3 — toggle single playback from any window.
    Blocked while a loop session is active to prevent interference."""
    if state.is_looping:
        return
    if state.is_playing:
        stop_playback()
    else:
        start_playback()

def _hotkey_loop():
    """NumPad4 — toggle loop playback from any window."""
    if state.is_recording:
        return
    if state.is_looping:
        stop_loop_playback()
        return
    if state.is_playing:
        try:
            eel.push_log('NUM4: stop single playback before starting loop.', 'warning')()
        except Exception:
            pass
        return
    # Resolve the target file — prefer the last-used loop file, then the
    # most recently loaded/recorded file.  Give clear feedback if neither exists.
    target = state.loop_file or state.current_recording_file
    if not target or not Path(str(target)).exists():
        try:
            eel.push_log('NUM4: no recording selected — choose a file first.', 'warning')()
        except Exception:
            pass
        return
    result = start_loop_playback(str(target))
    if not result['ok']:
        try:
            eel.push_log(f"Loop failed: {result['error']}", 'error')()
        except Exception:
            pass

def _register_hotkeys():
    if not KEYBOARD_AVAILABLE:
        return
    try:
        keyboard.on_press_key(79, lambda _: _hotkey_record(),   suppress=False)
        keyboard.on_press_key(80, lambda _: _hotkey_scrap(),    suppress=False)
        keyboard.on_press_key(81, lambda _: _hotkey_playback(), suppress=False)
        keyboard.on_press_key(75, lambda _: _hotkey_loop(),     suppress=False)
        logger.info("Global hotkeys registered: NumPad1=Record, NumPad2=Scrap, NumPad3=Playback, NumPad4=Loop")
    except Exception as e:
        logger.error(f"Hotkey registration failed: {e}")

def _unregister_hotkeys():
    if not KEYBOARD_AVAILABLE:
        return
    try:
        keyboard.unhook_all()
    except Exception:
        pass

# ---------------------------------------------------------------------------1132
# Entry point
# ---------------------------------------------------------------------------
def main():
    eel.init(str(WEB_DIR))

    # Start controller display thread
    state.display_running = True
    state.display_thread = threading.Thread(target=_controller_display_loop, daemon=True)
    state.display_thread.start()

    # Register global hotkeys
    _register_hotkeys()

    logger.info("GUI initialized")

    eel.start(
        'index.html',
        size=(600, 600),
        position=(100, 100),
        close_callback=_on_close,
        cmdline_args=['--disable-web-security'],
    )

if __name__ == '__main__':
    main()