#!/usr/bin/env python3
"""Test module per verificare il player audio (MusicPlayer + MusicBar)."""
import sys
import os
import tempfile

# Test import del modulo
print("=" * 60)
print("1. TEST IMPORT modulo")
print("=" * 60)

try:
    sys.path.insert(0, '/home/luke/Github/breeze')
    from breeze import music
    print("[OK] Module imported successfully")
except ImportError as e:
    print(f"[FAIL] Import error: {e}")
    sys.exit(1)

print(f"[_HAVE_GTK]: {music._HAVE_GTK}")
print(f"[_HAVE_GST]: {music._HAVE_GST}")

# Test costruzione headless
print("\n" + "=" * 60)
print("2. TEST HEADLESS (no display)")
print("=" * 60)

# NON forziamo DISPLAY vuoto: il test deve girare in un ambiente headless
# ma GTK4 richiede comunque un display valido per la costruzione del widget.
# Se we're in a terminal without X, we skip this test.

try:
    import gi
    gi.require_version('Gtk', '4.0')
    from gi.repository import Gtk
    display = Gtk.Widget.get_default_display()
    if display is None:
        print("[SKIP] No display available, skipping headless construction test")
    else:
        bar = music.MusicBar()
        print("[OK] MusicBar constructed")
        print(f"[_player is MusicPlayer]: {isinstance(bar.player, music.MusicPlayer)}")
        print(f"[buttons count]: {len(bar.buttons())}")
        print(f"[current_title]: {bar.current_title()}")
except Exception as e:
    print(f"[FAIL] Construction failed: {e}")

# Test GStreamer pipeline
print("\n" + "=" * 60)
print("3. TEST GSTREAMER PIPELINE")
print("=" * 60)

player = music.MusicPlayer()
print(f"[pipeline exists]: {player._pipeline is not None}")

if player._pipeline is not None:
    print("[OK] Playbin pipeline created")
else:
    print("[WARN] No pipeline (GStreamer unavailable)")

# Test load/play/pause/stop
print("\n" + "=" * 60)
print("4. TEST BASIC OPERATIONS")
print("=" * 60)

# Create a test audio file (1 second of silence)
with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
    test_wav = f.name

try:
    # Write a minimal WAV file (44 bytes header + 16000 samples * 2 bytes = ~32KB)
    import struct
    with open(test_wav, 'wb') as f:
        # RIFF header
        f.write(b'RIFF')
        f.write(struct.pack('<I', 32044))  # File size - 8
        f.write(b'WAVE')
        # fmt chunk
        f.write(b'fmt ')
        f.write(struct.pack('<I', 16))  # Chunk size
        f.write(struct.pack('<H', 1))  # PCM format
        f.write(struct.pack('<H', 1))  # Mono
        f.write(struct.pack('<I', 16000))  # Sample rate
        f.write(struct.pack('<I', 32000))  # Byte rate
        f.write(struct.pack('<H', 2))  # Block align
        f.write(struct.pack('<H', 16))  # Bits per sample
        # data chunk
        f.write(b'data')
        f.write(struct.pack('<I', 32000))  # Data size
        f.write(b'\x00' * 32000)  # Silence

    print(f"[OK] Test WAV file created: {test_wav}")
    
    # Test load
    result = player.load(test_wav)
    print(f"[load result]: {result}")
    
    if result:
        print(f"[current_index]: {player.current_index}")
        print(f"[title]: {player.title}")
        print(f"[tracks count]: {len(player.tracks)}")
        
        # Test play
        play_result = player.play()
        print(f"[play result]: {play_result}")
        
        if play_result:
            print(f"[is_playing]: {player.is_playing}")
            
            # Test pause/resume
            player.pause()
            print(f"[after pause]: state={player._state}")
            
            player.resume()
            print(f"[after resume]: state={player._state}")
            
            # Test stop
            player.stop()
            print(f"[after stop]: state={player._state}")
        
        # Test next/previous
        player.next_track()
        print(f"[after next_track]: current_index={player.current_index}")
        
        player.previous_track()
        print(f"[after previous_track]: current_index={player.current_index}")
        
        # Test volume
        player.set_volume(0.5)
        print(f"[volume set to 0.5]")
        
except Exception as e:
    print(f"[FAIL] Operations failed: {e}")
    import traceback
    traceback.print_exc()
finally:
    # Cleanup
    if os.path.exists(test_wav):
        os.unlink(test_wav)

# Test MusicBar queue operations
print("\n" + "=" * 60)
print("5. TEST MUSICBAR QUEUE OPERATIONS")
print("=" * 60)

bar = music.MusicBar()

# Create test folder with audio files
with tempfile.TemporaryDirectory() as test_dir:
    # Create a few test files
    for i in range(3):
        test_file = os.path.join(test_dir, f'test{i}.wav')
        with open(test_file, 'wb') as f:
            f.write(b'\x00' * 1024)  # Dummy data
    
    # Test load_folder
    n_tracks = bar.load_folder(test_dir)
    print(f"[load_folder found]: {n_tracks} tracks")
    print(f"[player.tracks count]: {len(bar.player.tracks)}")
    
    # Test load_file (should queue parent directory)
    if n_tracks > 0:
        load_result = bar.load_file(bar.player.tracks[0])
        print(f"[load_file result]: {load_result}")
        print(f"[player.current_index]: {bar.player.current_index}")
        
        # Test playback
        play_result = bar.play()
        print(f"[play result]: {play_result}")
        
        # Test navigation
        bar.next_track()
        print(f"[after next_track]: current_index={bar.player.current_index}")
        
        bar.previous_track()
        print(f"[after previous_track]: current_index={bar.player.current_index}")
        
        bar.stop()
        print(f"[after stop]: state={bar.player._state}")
    
    # Test non-existent folder
    n_tracks_missing = bar.load_folder('/nonexistent/folder')
    print(f"[load_folder missing folder]: {n_tracks_missing}")

print("\n" + "=" * 60)
print("6. TEST DEFAULT FOLDER HELPER")
print("=" * 60)

folder = music.default_folder()
print(f"[default_folder]: {folder!r}")

# Test with BREEZE_MUSIC_DIR
os.environ['BREEZE_MUSIC_DIR'] = '/tmp'
folder2 = music.default_folder()
print(f"[default_folder with BREEZE_MUSIC_DIR=/tmp]: {folder2!r}")

del os.environ['BREEZE_MUSIC_DIR']

print("\n" + "=" * 60)
print("7. TEST LOGGING")
print("=" * 60)

log_path = music._LOG_PATH
print(f"[log path]: {log_path}")
print(f"[log exists]: {os.path.exists(log_path)}")

if os.path.exists(log_path):
    try:
        with open(log_path, 'r') as f:
            content = f.read()
            lines = content.strip().split('\n')
            print(f"[log lines]: {len(lines)}")
            if lines:
                print(f"[last line]: {lines[-1][:100]}")
    except Exception as e:
        print(f"[FAIL] Could not read log: {e}")

print("\n" + "=" * 60)
print("TEST COMPLETATO")
print("=" * 60)