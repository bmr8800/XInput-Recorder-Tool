"""
RAW RECORDER - Captures every controller state change with microsecond precision
Scans slots 0-3 to find any physical controller (fixes slot issue).
"""

import time
import struct
import threading
from datetime import datetime
from pathlib import Path
from ctypes import windll, c_ushort, c_ubyte, c_short, c_ulong, Structure, POINTER, byref

class XINPUT_GAMEPAD(Structure):
    _fields_ = [
        ('wButtons', c_ushort),
        ('bLeftTrigger', c_ubyte),
        ('bRightTrigger', c_ubyte),
        ('sThumbLX', c_short),
        ('sThumbLY', c_short),
        ('sThumbRX', c_short),
        ('sThumbRY', c_short),
    ]

class XINPUT_STATE(Structure):
    _fields_ = [
        ('dwPacketNumber', c_ulong),
        ('Gamepad', XINPUT_GAMEPAD),
    ]

class RawRecorder:
    """Records raw controller data from the first active XInput slot (0-3)."""

    def __init__(self):
        self.samples = []
        self.recording = False
        self.start_time_ns = 0
        self.xinput = windll.xinput1_4
        self.last_packet = 0
        self.sample_count = 0
        self.active_slot = -1
        self.lock = threading.Lock()

    def _find_active_slot(self):
        """Return the first XInput slot (0-3) that has a connected controller."""
        state = XINPUT_STATE()
        for slot in range(4):
            if self.xinput.XInputGetState(slot, byref(state)) == 0:
                return slot
        return -1

    def start(self):
        """Start recording – captures EVERY state change from the active slot."""
        self.samples = []
        self.recording = True
        self.start_time_ns = time.perf_counter_ns()
        self.last_packet = 0
        self.sample_count = 0
        self.active_slot = self._find_active_slot()

        if self.active_slot == -1:
            print("\n⚠️ No controller detected on any XInput slot. Recording will capture nothing.")
            print("   Ensure your controller is connected and recognised as an XInput device.\n")
        else:
            print(f"\n✅ Controller detected on slot {self.active_slot}\n")

        print("=" * 60)
        print("RAW RECORDING ACTIVE")
        print("=" * 60)
        print("Capturing every controller state change (packet‑level).")
        print("Press Ctrl+C to stop recording.\n")

        try:
            while self.recording:
                now_ns = time.perf_counter_ns()
                elapsed_us = (now_ns - self.start_time_ns) // 1000

                # If we lost the controller (e.g., unplugged), re‑scan
                if self.active_slot == -1:
                    self.active_slot = self._find_active_slot()
                    if self.active_slot == -1:
                        time.sleep(0.01)
                        continue

                state = XINPUT_STATE()
                result = self.xinput.XInputGetState(self.active_slot, byref(state))
                if result == 0:
                    if state.dwPacketNumber != self.last_packet:
                        self.last_packet = state.dwPacketNumber
                        sample = {
                            'time_us': elapsed_us,
                            'lx': state.Gamepad.sThumbLX,
                            'ly': state.Gamepad.sThumbLY,
                            'rx': state.Gamepad.sThumbRX,
                            'ry': state.Gamepad.sThumbRY,
                            'lt': state.Gamepad.bLeftTrigger,
                            'rt': state.Gamepad.bRightTrigger,
                            'buttons': state.Gamepad.wButtons
                        }
                        self.samples.append(sample)
                        self.sample_count += 1

                        if self.sample_count % 100 == 0:
                            print(f"\rSamples captured: {self.sample_count}  |  "
                                  f"LX={sample['lx']:5d} LY={sample['ly']:5d} "
                                  f"RX={sample['rx']:5d} RY={sample['ry']:5d}", end="")
                else:
                    # Controller disconnected – reset slot and wait for re‑detection
                    self.active_slot = -1

                time.sleep(0.0005)  # 500 microseconds – faster than controller's native rate

        except KeyboardInterrupt:
            pass

        self.recording = False
        print(f"\n\n✓ Recording stopped: {len(self.samples)} samples captured")
        return self.samples

    def save(self, filename):
        """Save raw samples to binary file (20 bytes per sample + 12 byte header)."""
        if not self.samples:
            print("No samples to save")
            return

        with open(filename, 'wb') as f:
            # Header: Magic (IWPR), Version (3 = raw), Sample count
            f.write(struct.pack('<III', 0x49575052, 3, len(self.samples)))
            for s in self.samples:
                f.write(struct.pack('<Q', s['time_us']))      # 8 bytes
                f.write(struct.pack('<h', s['lx']))           # 2 bytes
                f.write(struct.pack('<h', s['ly']))           # 2 bytes
                f.write(struct.pack('<h', s['rx']))           # 2 bytes
                f.write(struct.pack('<h', s['ry']))           # 2 bytes
                f.write(struct.pack('<B', s['lt']))           # 1 byte
                f.write(struct.pack('<B', s['rt']))           # 1 byte
                f.write(struct.pack('<H', s['buttons']))      # 2 bytes
                # Total: 20 bytes per sample

        print(f"✓ Saved to: {filename}")
        print(f"  File size: {Path(filename).stat().st_size} bytes")
        print(f"  Samples: {len(self.samples)}")
        duration = (self.samples[-1]['time_us'] - self.samples[0]['time_us']) / 1_000_000
        print(f"  Duration: {duration:.2f} seconds")
        print(f"  Sample rate: {len(self.samples)/duration:.1f} Hz")

def main():
    print("=" * 60)
    print("RAW CONTROLLER RECORDER (Slot‑Scanning Version)")
    print("=" * 60)
    print("\nThis recorder automatically finds your physical controller on any XInput slot (0-3).")
    print("It captures raw, unfiltered input data.\n")
    input("Press Enter to start recording...")

    recorder = RawRecorder()
    samples = recorder.start()

    if samples:
        filename = f"raw_recording_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bin"
        recorder.save(filename)

        print("\n" + "=" * 60)
        print("NEXT STEPS")
        print("=" * 60)
        print(f"1. Run your main GUI to play back this recording.")
        print(f"2. Ensure the proxy DLL (XInput1_4.dll) is in your IW4x folder.")
        print(f"3. Toggle Playback Mode to ON and press Play.")

if __name__ == "__main__":
    main()