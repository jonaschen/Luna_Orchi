#!/usr/bin/env python3
import os
import sys
import subprocess
import argparse
import glob
import shutil
import time

# TermColors for beautiful terminal output
class TermColors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'

def check_dependencies():
    """Check if ffmpeg and ffprobe are installed."""
    for cmd in ['ffmpeg', 'ffprobe']:
        if shutil.which(cmd) is None:
            print(f"{TermColors.FAIL}{TermColors.BOLD}Error: '{cmd}' is not installed.{TermColors.ENDC}")
            print(f"Please install it using your system package manager (e.g., `sudo apt install ffmpeg`).")
            sys.exit(1)

def find_default_image():
    """Scan the current directory for common image files."""
    extensions = ('*.png', '*.jpg', '*.jpeg', '*.webp', '*.PNG', '*.JPG', '*.JPEG', '*.WEBP')
    images = []
    for ext in extensions:
        images.extend(glob.glob(ext))
    return sorted(images)

def find_default_audios():
    """Scan the current directory for common audio files."""
    extensions = ('*.m4a', '*.mp3', '*.wav', '*.ogg', '*.flac', '*.M4A', '*.MP3', '*.WAV', '*.OGG', '*.FLAC')
    audios = []
    for ext in extensions:
        audios.extend(glob.glob(ext))
    return sorted(audios)

def get_audio_info(audio_path):
    """Retrieve the duration and codec of the audio file using ffprobe."""
    info = {'duration': None, 'codec': None}
    try:
        # Get duration
        cmd_dur = [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', audio_path
        ]
        out_dur = subprocess.check_output(cmd_dur, stderr=subprocess.STDOUT, text=True)
        info['duration'] = float(out_dur.strip())
    except Exception:
        pass

    try:
        # Get codec of the first audio stream
        cmd_codec = [
            'ffprobe', '-v', 'error', '-select_streams', 'a:0',
            '-show_entries', 'stream=codec_name',
            '-of', 'default=noprint_wrappers=1:nokey=1', audio_path
        ]
        out_codec = subprocess.check_output(cmd_codec, stderr=subprocess.STDOUT, text=True)
        info['codec'] = out_codec.strip().lower()
    except Exception:
        pass

    return info

def format_time(seconds):
    """Format seconds into HH:MM:SS string."""
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

def parse_time_to_seconds(time_str):
    """Convert HH:MM:SS.xx time string to seconds."""
    parts = time_str.split(':')
    if len(parts) == 3:
        h, m, s = parts
        return float(h) * 3600 + float(m) * 60 + float(s)
    elif len(parts) == 2:
        m, s = parts
        return float(m) * 60 + float(s)
    try:
        return float(time_str)
    except ValueError:
        return 0.0

def print_progress_bar(current, total, prefix='', speed='', length=40):
    """Print a custom terminal progress bar."""
    if not total or total <= 0:
        sys.stdout.write(f'\r{prefix} | Processing... [Speed: {speed}]')
        sys.stdout.flush()
        return

    percent = 100 * (current / total)
    if percent > 100:
        percent = 100.0
    
    filled_length = int(length * current // total)
    bar = '█' * filled_length + '-' * (length - filled_length)
    
    time_curr = format_time(current)
    time_total = format_time(total)
    
    sys.stdout.write(
        f'\r{prefix} |{TermColors.CYAN}{bar}{TermColors.ENDC}| '
        f'{percent:5.1f}% ({time_curr}/{time_total}) [Speed: {speed}]'
    )
    sys.stdout.flush()

def convert_audio_to_video(audio_path, image_path, output_path, args, total_duration, codec, outro_path=None):
    """Run FFmpeg to combine the static image and audio into an MP4 video."""
    width, height = args.resolution.split('x')
    pad_color = args.pad_color
    fps = args.fps

    # FFmpeg command builder
    if outro_path:
        audio_opts = ['-c:a', 'aac', '-b:a', '256k']
        audio_msg = f"Transcoding & Concatenating Outro Song: {os.path.basename(outro_path)}"
        cmd = [
            'ffmpeg',
            '-y',                            # Overwrite output
            '-loop', '1',                    # Loop image
            '-framerate', str(fps),          # Image input framerate
            '-i', image_path,                # Image input
            '-i', audio_path,                # Main audio input
            '-i', outro_path,                # Outro audio input
            '-filter_complex',
            f"[1:a][2:a]concat=n=2:v=0:a=1[a];"
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}[v]",
            '-map', '[v]',
            '-map', '[a]',
            '-c:v', 'libx264',
            '-preset', args.preset,
            '-tune', 'stillimage',
            '-crf', str(args.crf),
            *audio_opts,
            '-pix_fmt', 'yuv420p',
            '-t', f"{total_duration:.3f}",   # Stop exactly at total duration
            '-progress', '-',                # Write progress to stdout
            output_path
        ]
    else:
        filter_complex = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
        )
        if codec == 'aac' and not args.reencode_audio:
            audio_opts = ['-c:a', 'copy']
            audio_msg = "Copying Audio (Lossless/Instant)"
        else:
            audio_opts = ['-c:a', 'aac', '-b:a', '256k']
            audio_msg = f"Transcoding Audio to AAC (256k) [Source: {codec or 'unknown'}]"

        cmd = [
            'ffmpeg',
            '-y',                            # Overwrite output
            '-loop', '1',                    # Loop image
            '-framerate', str(fps),          # Image input framerate
            '-i', image_path,                # Image input
            '-i', audio_path,                # Audio input
            '-filter_complex', filter_complex,
            '-c:v', 'libx264',
            '-preset', args.preset,
            '-tune', 'stillimage',
            '-crf', str(args.crf),
            *audio_opts,
            '-pix_fmt', 'yuv420p',
            '-t', f"{total_duration:.3f}",   # Stop exactly at total duration
            '-progress', '-',                # Write progress to stdout
            output_path
        ]

    print(f"\n{TermColors.BOLD}{TermColors.BLUE}Processing:{TermColors.ENDC} {os.path.basename(audio_path)}")
    print(f"  {TermColors.BOLD}Image Background:{TermColors.ENDC} {os.path.basename(image_path)}")
    print(f"  {TermColors.BOLD}Audio Strategy:{TermColors.ENDC}   {audio_msg}")
    print(f"  {TermColors.BOLD}Output Video:{TermColors.ENDC}     {os.path.basename(output_path)}")
    
    # Run FFmpeg process
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        bufsize=1
    )

    out_time_secs = 0.0
    speed = '0.0x'
    
    try:
        # Read from stdout which contains the key=value progress output
        while True:
            line = process.stdout.readline()
            if not line:
                break
            
            line = line.strip()
            if line.startswith('out_time_us='):
                try:
                    out_time_secs = float(line.split('=', 1)[1]) / 1000000.0
                except ValueError:
                    pass
            elif line.startswith('out_time='):
                # Fallback to string time parsing
                try:
                    out_time_secs = parse_time_to_seconds(line.split('=', 1)[1])
                except Exception:
                    pass
            elif line.startswith('speed='):
                speed = line.split('=', 1)[1].strip()
            elif line.startswith('progress='):
                prog = line.split('=', 1)[1].strip()
                if prog == 'end':
                    # Ensure progress bar shows 100%
                    if total_duration:
                        out_time_secs = total_duration
                print_progress_bar(out_time_secs, total_duration, prefix='  Progress', speed=speed)
                if prog == 'end':
                    break
            
            # Periodically check if the process died
            if process.poll() is not None:
                break
                
        # Wait for the process to fully close
        process.wait()
        
        # Verify result
        if process.returncode != 0:
            print(f"\n{TermColors.FAIL}Error: FFmpeg execution failed. Check errors printed above.{TermColors.ENDC}")
            return False
        else:
            print_progress_bar(total_duration, total_duration, prefix='  Progress', speed=speed)
            print(f"\n{TermColors.GREEN}Successfully created {os.path.basename(output_path)}!{TermColors.ENDC}")
            return True
            
    except KeyboardInterrupt:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
        print(f"\n{TermColors.FAIL}Cancelled by user.{TermColors.ENDC}")
        sys.exit(130)

def main():
    check_dependencies()

    parser = argparse.ArgumentParser(
        description="Convert static image and audio files into YouTube-compatible MP4 videos.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument('-a', '--audio', nargs='*', help='Audio file path(s). Scans current dir if not specified.')
    parser.add_argument('-i', '--image', help='Background image path. Scans current dir if not specified.')
    parser.add_argument('-r', '--resolution', default='1920x1080', help='Target resolution for the video.')
    parser.add_argument('-f', '--fps', type=int, default=10, help='Frame rate of the video. 10 fps is standard and efficient for static images.')
    parser.add_argument('-c', '--crf', type=int, default=18, help='Constant Rate Factor for x264 (lower is higher quality, range 0-51).')
    parser.add_argument('-p', '--preset', default='veryfast', choices=['ultrafast', 'superfast', 'veryfast', 'faster', 'fast', 'medium', 'slow', 'slower', 'veryslow'], help='H.264 compression preset.')
    parser.add_argument('--pad-color', default='black', help='Background padding color for non-16:9 images (e.g. black, white, blue).')
    parser.add_argument('--reencode-audio', action='store_true', help='Force re-encoding audio to AAC even if the source is already AAC.')
    parser.add_argument('--outro', help='Outro audio file path to concatenate at the end of the video.')
    parser.add_argument('-y', '--yes', action='store_true', help='Run automatically without interactive prompts.')
    args = parser.parse_args()

    # Determine background image
    image_path = args.image
    if not image_path:
        images = find_default_image()
        if len(images) == 1:
            image_path = images[0]
        elif len(images) > 1:
            print(f"{TermColors.WARNING}Multiple image files found in the current directory:{TermColors.ENDC}")
            for idx, img in enumerate(images, 1):
                print(f"  {idx}. {img}")
            try:
                choice = input(f"Select background image (1-{len(images)}): ")
                choice_idx = int(choice) - 1
                if 0 <= choice_idx < len(images):
                    image_path = images[choice_idx]
                else:
                    raise ValueError
            except (ValueError, KeyboardInterrupt, EOFError):
                print(f"\n{TermColors.FAIL}Invalid selection or exit. Exiting.{TermColors.ENDC}")
                sys.exit(1)
        else:
            print(f"{TermColors.FAIL}Error: No image files (*.png, *.jpg, etc.) found in the current directory.{TermColors.ENDC}")
            print("Please specify an image with `-i <image_path>` or place one in the directory.")
            sys.exit(1)

    # Validate image existence
    if not os.path.isfile(image_path):
        print(f"{TermColors.FAIL}Error: Image file '{image_path}' not found.{TermColors.ENDC}")
        sys.exit(1)

    # Determine audio files
    audio_files = args.audio
    if not audio_files:
        audio_files = find_default_audios()
        if not audio_files:
            print(f"{TermColors.FAIL}Error: No audio files (*.m4a, *.mp3, etc.) found in the current directory.{TermColors.ENDC}")
            print("Please specify audio file(s) with `-a <path>` or place audio files in the directory.")
            sys.exit(1)

    # Validate audio files existence
    valid_audios = []
    for audio in audio_files:
        if os.path.isfile(audio):
            valid_audios.append(audio)
        else:
            print(f"{TermColors.WARNING}Warning: Audio file '{audio}' not found. Skipping.{TermColors.ENDC}")
    
    if not valid_audios:
        print(f"{TermColors.FAIL}Error: No valid audio files specified.{TermColors.ENDC}")
        sys.exit(1)

    # Display processing summary
    print(f"\n{TermColors.HEADER}{TermColors.BOLD}=== YouTube Podcast Video Creator ==={TermColors.ENDC}")
    print(f"{TermColors.BOLD}Background Image:{TermColors.ENDC} {image_path}")
    print(f"{TermColors.BOLD}Audio Files to process ({len(valid_audios)}):{TermColors.ENDC}")
    for audio in valid_audios:
        info = get_audio_info(audio)
        dur_str = format_time(info['duration']) if info['duration'] else 'Unknown duration'
        codec_str = info['codec'] or 'unknown codec'
        print(f"  - {audio} ({dur_str}, codec: {codec_str})")
    print(f"{TermColors.BOLD}Target Resolution:{TermColors.ENDC} {args.resolution}")
    print(f"{TermColors.BOLD}FPS:{TermColors.ENDC}               {args.fps}")
    print(f"{TermColors.BOLD}CRF (Quality):{TermColors.ENDC}     {args.crf}")
    print("=" * 35)

    # Ask for confirmation
    if not args.yes:
        try:
            confirm = input(f"\nProceed with conversion? [Y/n]: ")
            if confirm.strip().lower() not in ['', 'y', 'yes']:
                print(f"{TermColors.WARNING}Aborted by user.{TermColors.ENDC}")
                sys.exit(0)
        except (KeyboardInterrupt, EOFError):
            print(f"\n{TermColors.WARNING}Aborted by user.{TermColors.ENDC}")
            sys.exit(0)

    # Run processing
    # Validate outro if provided
    outro_path = args.outro
    if outro_path and not os.path.isfile(outro_path):
        print(f"{TermColors.FAIL}Error: Outro audio file '{outro_path}' not found.{TermColors.ENDC}")
        sys.exit(1)

    success_count = 0
    for audio in valid_audios:
        # Determine output file name (replace extension with .mp4)
        base, _ = os.path.splitext(audio)
        output_path = base + ".mp4"
        
        info = get_audio_info(audio)
        total_dur = info['duration']
        
        # Add outro duration if present
        if outro_path:
            outro_info = get_audio_info(outro_path)
            if outro_info['duration'] and total_dur:
                total_dur += outro_info['duration']
        
        success = convert_audio_to_video(
            audio_path=audio,
            image_path=image_path,
            output_path=output_path,
            args=args,
            total_duration=total_dur,
            codec=info['codec'],
            outro_path=outro_path
        )
        if success:
            success_count += 1

    print(f"\n{TermColors.HEADER}{TermColors.BOLD}=== Summary ==={TermColors.ENDC}")
    print(f"Successfully converted: {success_count}/{len(valid_audios)} files.")
    if success_count == len(valid_audios):
        print(f"{TermColors.GREEN}{TermColors.BOLD}All conversions completed successfully!{TermColors.ENDC}\n")
    else:
        print(f"{TermColors.WARNING}Some conversions failed.{TermColors.ENDC}\n")

if __name__ == '__main__':
    main()
