"""
RAW PLAYER - Plays back raw data with precise timing
Handles button states, stick values, and timing accurately
"""

import time
import struct
import threading
from pathlib import Path
from vgamepad import VX360Gamepad, XUSB_BUTTON

class RawPlayer:
    """Plays back raw recorded data with perfect timing"""
    
    def __init__(self):
        self.gamepad = None
        self.samples = []
        self.playing = False
        self.last_buttons = 0
        
    def init(self):
        """Initialize virtual controller"""
        try:
            self.gamepad = VX360Gamepad()
            self.gamepad.reset()
            self.gamepad.update()
            print("✓ Virtual controller ready")
            
            # Test the controller
            print("  Testing... (watch IW4x for quick stick movement)")
            self.gamepad.right_joystick(30000, 0)
            self.gamepad.update()
            time.sleep(0.05)
            self.gamepad.right_joystick(0, 0)
            self.gamepad.update()
            print("  ✓ Test complete")
            
            return True
        except Exception as e:
            print(f"✗ Failed: {e}")
            return False
    
    def load(self, filename):
        """Load raw recording"""
        try:
            with open(filename, 'rb') as f:
                magic = struct.unpack('<I', f.read(4))[0]
                if magic != 0x49575052:
                    print("Invalid file format")
                    return False
                
                version = struct.unpack('<I', f.read(4))[0]
                count = struct.unpack('<I', f.read(4))[0]
                
                print(f"Loading {count} samples (version {version})...")
                self.samples = []
                
                for _ in range(count):
                    data = f.read(20)
                    if len(data) < 20:
                        break
                    
                    time_us, lx, ly, rx, ry, lt, rt, buttons = struct.unpack('<QhhhhBBH', data)
                    self.samples.append({
                        'time_us': time_us,
                        'lx': lx, 'ly': ly,
                        'rx': rx, 'ry': ry,
                        'lt': lt, 'rt': rt,
                        'buttons': buttons
                    })
            
            if not self.samples:
                print("No samples loaded")
                return False
            
            # Calculate statistics
            duration = (self.samples[-1]['time_us'] - self.samples[0]['time_us']) / 1_000_000
            print(f"\n✓ Loaded {len(self.samples)} samples")
            print(f"  Duration: {duration:.2f} seconds")
            print(f"  Sample rate: {len(self.samples)/duration:.1f} Hz")
            
            # Show raw value ranges
            lx_vals = [s['lx'] for s in self.samples]
            ly_vals = [s['ly'] for s in self.samples]
            rx_vals = [s['rx'] for s in self.samples]
            ry_vals = [s['ry'] for s in self.samples]
            
            print(f"\nRaw value ranges in recording:")
            print(f"  Left X: {min(lx_vals):6d} to {max(lx_vals):6d} (range: {max(lx_vals)-min(lx_vals):6d})")
            print(f"  Left Y: {min(ly_vals):6d} to {max(ly_vals):6d} (range: {max(ly_vals)-min(ly_vals):6d})")
            print(f"  Right X: {min(rx_vals):6d} to {max(rx_vals):6d} (range: {max(rx_vals)-min(rx_vals):6d})")
            print(f"  Right Y: {min(ry_vals):6d} to {max(ry_vals):6d} (range: {max(ry_vals)-min(ry_vals):6d})")
            
            # Check for button presses
            button_count = sum(1 for s in self.samples if s['buttons'] != 0)
            print(f"\nButton presses detected: {button_count} samples with non-zero buttons")
            
            return True
            
        except Exception as e:
            print(f"Load error: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def _update_buttons(self, buttons):
        """Efficient button state update - only change what's different"""
        if not self.gamepad:
            return
        
        # Button mapping
        button_map = [
            (0x1000, XUSB_BUTTON.XUSB_GAMEPAD_A),
            (0x2000, XUSB_BUTTON.XUSB_GAMEPAD_B),
            (0x4000, XUSB_BUTTON.XUSB_GAMEPAD_X),
            (0x8000, XUSB_BUTTON.XUSB_GAMEPAD_Y),
            (0x0001, XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP),
            (0x0002, XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN),
            (0x0004, XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT),
            (0x0008, XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT),
            (0x0010, XUSB_BUTTON.XUSB_GAMEPAD_START),
            (0x0020, XUSB_BUTTON.XUSB_GAMEPAD_BACK),
            (0x0040, XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB),
            (0x0080, XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB),
            (0x0100, XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER),
            (0x0200, XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER),
        ]
        
        # Detect changed buttons
        changed = self.last_buttons ^ buttons
        
        for mask, button in button_map:
            if changed & mask:
                if buttons & mask:
                    self.gamepad.press_button(button)
                else:
                    self.gamepad.release_button(button)
        
        self.last_buttons = buttons
    
    def play(self):
        """Play back with microsecond precision"""
        if not self.samples or not self.gamepad:
            return
        
        self.playing = True
        self.last_buttons = 0
        
        print("\n" + "=" * 60)
        print("PLAYBACK ACTIVE")
        print("=" * 60)
        
        start_ns = time.perf_counter_ns()
        first_time = self.samples[0]['time_us']
        total = len(self.samples)
        
        # Pre-calculate all target times for efficiency
        target_times = [start_ns + ((s['time_us'] - first_time) * 1000) for s in self.samples]
        
        last_print = time.time()
        
        for i, sample in enumerate(self.samples):
            if not self.playing:
                break
            
            # Wait with high precision
            while time.perf_counter_ns() < target_times[i]:
                pass
            
            # Send ALL controller state at once
            self.gamepad.left_joystick(sample['lx'], sample['ly'])
            self.gamepad.right_joystick(sample['rx'], sample['ry'])
            self.gamepad.left_trigger(sample['lt'])
            self.gamepad.right_trigger(sample['rt'])
            self._update_buttons(sample['buttons'])
            
            # Single update for all changes
            self.gamepad.update()
            
            # Progress indicator
            if time.time() - last_print > 1.0:
                last_print = time.time()
                percent = (i / total) * 100
                print(f"  Progress: {i}/{total} ({percent:.1f}%) | "
                      f"RX={sample['rx']:5d} RY={sample['ry']:5d}")
        
        # Cleanup
        self.gamepad.reset()
        self.gamepad.update()
        self.playing = False
        print("\n✓ Playback complete!")
    
    def stop(self):
        self.playing = False
        if self.gamepad:
            self.gamepad.reset()
            self.gamepad.update()

def find_recordings():
    """Find raw recording files"""
    recordings = []
    
    # Search current directory for raw recordings (version 3)
    for f in Path.cwd().glob("raw_recording_*.bin"):
        recordings.append(f)
    
    # Also find older recordings
    for f in Path.cwd().glob("recording_*.bin"):
        if f not in recordings:
            recordings.append(f)
    
    return sorted(recordings, key=lambda x: x.stat().st_mtime, reverse=True)

def main():
    import sys
    
    print("=" * 60)
    print("RAW PLAYER - Perfect Timing Playback")
    print("=" * 60)
    
    recordings = find_recordings()
    
    if not recordings:
        print("\n❌ No recordings found!")
        print("\nFirst, create a recording:")
        print("  python raw_recorder.py")
        return
    
    print(f"\nFound {len(recordings)} recording(s):")
    for i, rec in enumerate(recordings):
        size = rec.stat().st_size
        samples = (size - 12) // 20 if size > 12 else 0
        modified = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(rec.stat().st_mtime))
        
        # Check if it's a raw recording (from filename)
        is_raw = "raw_recording" in rec.name
        print(f"  {i+1}. {rec.name} ({samples} samples) - {modified} {'(RAW)' if is_raw else ''}")
    
    # Select recording
    if len(sys.argv) > 1:
        filename = sys.argv[1]
    else:
        choice = input("\nSelect number (or Enter for latest): ")
        if choice.isdigit() and 1 <= int(choice) <= len(recordings):
            filename = str(recordings[int(choice)-1])
        else:
            filename = str(recordings[0])
    
    print(f"\nUsing: {Path(filename).name}")
    
    player = RawPlayer()
    
    if not player.init():
        print("\n❌ Failed to initialize virtual controller")
        print("Solutions:")
        print("  1. Run as Administrator")
        print("  2. Install ViGEmBus driver")
        print("  3. Restart your computer")
        return
    
    if not player.load(filename):
        return
    
    print("\n" + "=" * 60)
    print("READY FOR PLAYBACK")
    print("=" * 60)
    print("\nPreparations:")
    print("  1. IW4x is running and in-game")
    print("  2. Physical controller is UNPLUGGED")
    print("  3. IW4x window is in focus")
    print("\nPress Enter to start playback...")
    input()
    
    try:
        player.play()
    except KeyboardInterrupt:
        player.stop()
        print("\n⏹ Playback stopped")

if __name__ == "__main__":
    main()