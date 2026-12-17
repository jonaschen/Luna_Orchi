#!/usr/bin/env python3
import os
import sys
import json
import urllib.parse
import subprocess
import threading
import shutil
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

# Port to run the server on
PORT = 8080

# Active tasks management
class ConversionManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.active_job = None
        self.queue = []
        self.history = []
        self.stop_requested = False
        self.current_process = None
        self.worker_thread = None

    def add_job(self, image, audios, resolution, fps, preset, crf, pad_color, outro=None):
        with self.lock:
            job = {
                'id': str(time.time()),
                'image': image,
                'audios': audios,
                'resolution': resolution,
                'fps': fps,
                'preset': preset,
                'crf': crf,
                'pad_color': pad_color,
                'outro': outro,
                'status': 'queued',
                'progress': 0.0,
                'current_audio': '',
                'speed': '0.0x',
                'time_elapsed': '00:00',
                'time_total': '00:00',
                'completed_files': [],
                'failed_files': [],
                'total_files': len(audios)
            }
            self.queue.append(job)
            self.start_worker()
            return job['id']

    def start_worker(self):
        if self.worker_thread is None or not self.worker_thread.is_alive():
            self.stop_requested = False
            self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
            self.worker_thread.start()

    def cancel_active(self):
        with self.lock:
            self.stop_requested = True
            if self.current_process:
                self.current_process.terminate()
            # Clear queue
            self.queue.clear()

    def get_status(self):
        with self.lock:
            if self.active_job:
                return {
                    'status': 'running',
                    'job': self.active_job.copy(),
                    'queue_len': len(self.queue)
                }
            elif self.queue:
                return {
                    'status': 'queued',
                    'queue_len': len(self.queue)
                }
            else:
                return {
                    'status': 'idle',
                    'history': self.history[-5:] # return last 5 jobs
                }

    def _worker_loop(self):
        while True:
            with self.lock:
                if not self.queue:
                    self.active_job = None
                    break
                self.active_job = self.queue.pop(0)
                self.active_job['status'] = 'running'
                self.stop_requested = False

            job = self.active_job
            image_path = job['image']
            outro_path = job.get('outro')
            if outro_path and not os.path.isfile(outro_path):
                outro_path = None
            
            for index, audio_path in enumerate(job['audios']):
                with self.lock:
                    if self.stop_requested:
                        break
                    job['current_audio'] = os.path.basename(audio_path)
                    job['progress'] = 0.0
                    job['speed'] = '0.0x'

                # Determine output path
                base, _ = os.path.splitext(audio_path)
                output_path = base + ".mp4"

                # Get audio metadata
                audio_info = get_audio_info(audio_path)
                total_duration = audio_info['duration']
                codec = audio_info['codec']

                # Add outro duration if present
                if outro_path and total_duration:
                    outro_info = get_audio_info(outro_path)
                    if outro_info['duration']:
                        total_duration += outro_info['duration']

                # Build filter complex
                width, height = job['resolution'].split('x')
                pad_color = job['pad_color']
                fps = job['fps']
                preset = job['preset']
                crf = job['crf']

                if outro_path:
                    audio_opts = ['-c:a', 'aac', '-b:a', '256k']
                    cmd = [
                        'ffmpeg',
                        '-y',
                        '-loop', '1',
                        '-framerate', str(fps),
                        '-i', image_path,
                        '-i', audio_path,
                        '-i', outro_path,
                        '-filter_complex',
                        f"[1:a][2:a]concat=n=2:v=0:a=1[a];"
                        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}[v]",
                        '-map', '[v]',
                        '-map', '[a]',
                        '-c:v', 'libx264',
                        '-preset', preset,
                        '-tune', 'stillimage',
                        '-crf', str(crf),
                        *audio_opts,
                        '-pix_fmt', 'yuv420p',
                        '-t', f"{total_duration:.3f}",
                        '-progress', '-',
                        output_path
                    ]
                else:
                    filter_complex = (
                        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad_color}"
                    )

                    if codec == 'aac':
                        audio_opts = ['-c:a', 'copy']
                    else:
                        audio_opts = ['-c:a', 'aac', '-b:a', '256k']

                    cmd = [
                        'ffmpeg',
                        '-y',
                        '-loop', '1',
                        '-framerate', str(fps),
                        '-i', image_path,
                        '-i', audio_path,
                        '-filter_complex', filter_complex,
                        '-c:v', 'libx264',
                        '-preset', preset,
                        '-tune', 'stillimage',
                        '-crf', str(crf),
                        *audio_opts,
                        '-pix_fmt', 'yuv420p',
                        '-t', f"{total_duration:.3f}",
                        '-progress', '-',
                        output_path
                    ]

                # Spawn subprocess
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=None, text=True, bufsize=1)
                with self.lock:
                    self.current_process = proc

                out_time_secs = 0.0
                speed = '0.0x'
                
                try:
                    while True:
                        line = proc.stdout.readline()
                        if not line:
                            break
                        line = line.strip()
                        if line.startswith('out_time_us='):
                            try:
                                out_time_secs = float(line.split('=', 1)[1]) / 1000000.0
                            except ValueError:
                                pass
                        elif line.startswith('out_time='):
                            try:
                                out_time_secs = parse_time_to_seconds(line.split('=', 1)[1])
                            except Exception:
                                pass
                        elif line.startswith('speed='):
                            speed = line.split('=', 1)[1].strip()
                        elif line.startswith('progress='):
                            prog = line.split('=', 1)[1].strip()
                            
                            with self.lock:
                                if total_duration and total_duration > 0:
                                    percent = (out_time_secs / total_duration) * 100.0
                                    job['progress'] = min(percent, 100.0)
                                else:
                                    job['progress'] = 0.0
                                    
                                job['speed'] = speed
                                job['time_elapsed'] = format_time(out_time_secs)
                                job['time_total'] = format_time(total_duration) if total_duration else 'Unknown'
                                
                            if prog == 'end':
                                break
                                
                        if proc.poll() is not None:
                            break
                    
                    proc.wait()
                    
                    with self.lock:
                        if proc.returncode == 0 and not self.stop_requested:
                            job['completed_files'].append(os.path.basename(audio_path))
                        else:
                            job['failed_files'].append(os.path.basename(audio_path))
                            
                except Exception as e:
                    proc.terminate()
                    with self.lock:
                        job['failed_files'].append(os.path.basename(audio_path))

            # Job finished or cancelled
            with self.lock:
                if self.stop_requested:
                    job['status'] = 'cancelled'
                else:
                    job['status'] = 'completed'
                self.history.append(job)
                self.active_job = None
                self.current_process = None

# Global manager instance
manager = ConversionManager()

# Helper utilities
def get_audio_info(audio_path):
    info = {'duration': None, 'codec': None}
    try:
        cmd_dur = [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', audio_path
        ]
        out_dur = subprocess.check_output(cmd_dur, stderr=subprocess.STDOUT, text=True)
        info['duration'] = float(out_dur.strip())
    except Exception:
        pass

    try:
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
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

def parse_time_to_seconds(time_str):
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

def get_mime_type(file_path):
    _, ext = os.path.splitext(file_path.lower())
    mimes = {
        '.png': 'image/png',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.webp': 'image/webp',
        '.mp4': 'video/mp4',
        '.m4a': 'audio/mp4',
        '.mp3': 'audio/mpeg',
        '.wav': 'audio/wav',
        '.ogg': 'audio/ogg',
        '.flac': 'audio/flac',
        '.html': 'text/html; charset=utf-8',
        '.css': 'text/css',
        '.js': 'application/javascript'
    }
    return mimes.get(ext, 'application/octet-stream')

def list_files():
    images = []
    audios = []
    videos = []
    
    img_exts = ('.png', '.jpg', '.jpeg', '.webp')
    aud_exts = ('.m4a', '.mp3', '.wav', '.ogg', '.flac')
    vid_exts = ('.mp4',)
    
    for f in sorted(os.listdir('.')):
        if not os.path.isfile(f):
            continue
        ext = os.path.splitext(f.lower())[1]
        size = os.path.getsize(f)
        
        if ext in img_exts:
            images.append({'name': f, 'size': size})
        elif ext in aud_exts:
            info = get_audio_info(f)
            audios.append({
                'name': f,
                'size': size,
                'duration': format_time(info['duration']) if info['duration'] else 'Unknown',
                'codec': info['codec'] or 'unknown'
            })
        elif ext in vid_exts:
            videos.append({'name': f, 'size': size})
            
    return {'images': images, 'audios': audios, 'videos': videos}

# Request handler for web UI
class PodcastRequestHandler(BaseHTTPRequestHandler):
    def send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))

    def send_error_json(self, status, message):
        self.send_json({'error': message}, status)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        
        # Route: Main page
        if path == '/':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(HTML_CONTENT.encode('utf-8'))
            return
            
        # Route: API Files List
        elif path == '/api/files':
            try:
                self.send_json(list_files())
            except Exception as e:
                self.send_error_json(500, str(e))
            return
            
        # Route: API Active Status
        elif path == '/api/status':
            self.send_json(manager.get_status())
            return
            
        # Route: Serve file contents (download/stream)
        elif path.startswith('/files/'):
            filename = urllib.parse.unquote(path[7:])
            filename = os.path.basename(filename) # safety
            file_path = os.path.join(os.getcwd(), filename)
            
            if not os.path.isfile(file_path):
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"File not found")
                return
                
            range_header = self.headers.get('Range')
            if range_header:
                self.serve_file_range(file_path, range_header)
            else:
                self.serve_file_full(file_path)
            return
            
        # 404 Not Found
        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Not Found")

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        
        # Route: File upload (raw body mode)
        if path == '/api/upload':
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                filename = self.headers.get('X-File-Name')
                if not filename:
                    self.send_error_json(400, "Missing X-File-Name header")
                    return
                filename = urllib.parse.unquote(filename)
                filename = os.path.basename(filename) # safety prevent dir traversal
                
                # Read chunks to avoid reading entire file into memory at once if huge
                bytes_left = content_length
                chunk_size = 1024 * 1024 # 1MB chunks
                
                with open(filename, 'wb') as f:
                    while bytes_left > 0:
                        to_read = min(chunk_size, bytes_left)
                        chunk = self.rfile.read(to_read)
                        if not chunk:
                            break
                        f.write(chunk)
                        bytes_left -= len(chunk)
                        
                self.send_json({'success': True, 'filename': filename})
            except Exception as e:
                self.send_error_json(500, f"Upload failed: {str(e)}")
            return
            
        # Route: Start convert job
        elif path == '/api/convert':
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length).decode('utf-8')
                data = json.loads(body)
                
                image = data.get('image')
                audios = data.get('audios', [])
                resolution = data.get('resolution', '1920x1080')
                fps = int(data.get('fps', 2))
                preset = data.get('preset', 'veryfast')
                crf = int(data.get('crf', 18))
                pad_color = data.get('pad_color', 'black')
                outro = data.get('outro')
                
                if not image or not os.path.isfile(image):
                    self.send_error_json(400, "Invalid background image selected")
                    return
                if not audios:
                    self.send_error_json(400, "No audio files selected")
                    return
                
                valid_audios = [a for a in audios if os.path.isfile(a)]
                if not valid_audios:
                    self.send_error_json(400, "No valid audio files found")
                    return
                    
                job_id = manager.add_job(
                    image=image,
                    audios=valid_audios,
                    resolution=resolution,
                    fps=fps,
                    preset=preset,
                    crf=crf,
                    pad_color=pad_color,
                    outro=outro
                )
                self.send_json({'success': True, 'job_id': job_id})
            except Exception as e:
                self.send_error_json(500, str(e))
            return
            
        # Route: Cancel active job
        elif path == '/api/cancel':
            manager.cancel_active()
            self.send_json({'success': True})
            return

        # Route: Delete file
        elif path == '/api/delete':
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length).decode('utf-8')
                data = json.loads(body)
                filename = data.get('filename')
                if not filename:
                    self.send_error_json(400, "Missing filename")
                    return
                filename = os.path.basename(filename) # safety
                if os.path.isfile(filename):
                    os.remove(filename)
                    self.send_json({'success': True})
                else:
                    self.send_error_json(404, "File not found")
            except Exception as e:
                self.send_error_json(500, str(e))
            return

        self.send_response(404)
        self.end_headers()
        self.wfile.write(b"Not Found")

    def serve_file_full(self, file_path):
        try:
            size = os.path.getsize(file_path)
            mime_type = get_mime_type(file_path)
            self.send_response(200)
            self.send_header('Content-Type', mime_type)
            self.send_header('Content-Length', str(size))
            self.send_header('Accept-Ranges', 'bytes')
            self.end_headers()
            with open(file_path, 'rb') as f:
                shutil.copyfileobj(f, self.wfile)
        except Exception as e:
            self.send_error(500, str(e))

    def serve_file_range(self, file_path, range_header):
        try:
            size = os.path.getsize(file_path)
            mime_type = get_mime_type(file_path)
            
            range_str = range_header.replace('bytes=', '')
            parts = range_str.split('-')
            start = int(parts[0]) if parts[0] else 0
            end = int(parts[1]) if (len(parts) > 1 and parts[1]) else size - 1
            
            if start >= size or end >= size or start > end:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.end_headers()
                return
                
            chunk_length = end - start + 1
            
            self.send_response(206)
            self.send_header('Content-Type', mime_type)
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.send_header('Content-Length', str(chunk_length))
            self.send_header('Accept-Ranges', 'bytes')
            self.end_headers()
            
            with open(file_path, 'rb') as f:
                f.seek(start)
                remaining = chunk_length
                buffer_size = 128 * 1024
                while remaining > 0:
                    to_read = min(buffer_size, remaining)
                    chunk = f.read(to_read)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except Exception as e:
            # Connection broken by browser scrolling is normal, suppress logs
            pass

# HTML Frontend served as a string
HTML_CONTENT = """
<!DOCTYPE html>
<html lang="zh-TW">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Luna Podcast Video Studio</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=Outfit:wght@400;600;700;800&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-primary: #0b0f19;
            --bg-secondary: rgba(17, 24, 39, 0.7);
            --bg-card: rgba(31, 41, 55, 0.5);
            --border-color: rgba(255, 255, 255, 0.08);
            --text-primary: #f3f4f6;
            --text-secondary: #9ca3af;
            --accent-cyan: #00f2fe;
            --accent-blue: #4facfe;
            --accent-purple: #8a2be2;
            --accent-glow: linear-gradient(135deg, #00f2fe 0%, #4facfe 100%);
            --success: #10b981;
            --warning: #f59e0b;
            --error: #ef4444;
        }

        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }

        body {
            font-family: 'Inter', system-ui, sans-serif;
            background-color: var(--bg-primary);
            color: var(--text-primary);
            background-image: 
                radial-gradient(at 0% 0%, rgba(138, 43, 226, 0.12) 0px, transparent 50%),
                radial-gradient(at 100% 100%, rgba(0, 242, 254, 0.12) 0px, transparent 50%);
            background-attachment: fixed;
            min-height: 100vh;
            padding-bottom: 3rem;
        }

        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 1.5rem 2.5rem;
            background: rgba(11, 15, 25, 0.85);
            backdrop-filter: blur(16px);
            border-bottom: 1px solid var(--border-color);
            position: sticky;
            top: 0;
            z-index: 100;
        }

        .logo-area {
            display: flex;
            align-items: center;
            gap: 0.75rem;
        }

        .logo-icon {
            font-size: 2rem;
            filter: drop-shadow(0 0 10px rgba(0, 242, 254, 0.4));
        }

        .logo-title {
            font-family: 'Outfit', sans-serif;
            font-size: 1.5rem;
            font-weight: 800;
            background: linear-gradient(to right, #ffffff, #a5b4fc, #00f2fe);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        .status-badge {
            display: flex;
            align-items: center;
            gap: 0.5rem;
            background: rgba(16, 185, 129, 0.1);
            color: var(--success);
            padding: 0.4rem 0.8rem;
            border-radius: 9999px;
            font-size: 0.85rem;
            font-weight: 500;
            border: 1px solid rgba(16, 185, 129, 0.2);
        }

        .pulse-dot {
            width: 8px;
            height: 8px;
            background-color: var(--success);
            border-radius: 50%;
            display: inline-block;
            box-shadow: 0 0 8px var(--success);
            animation: pulse 2s infinite;
        }

        @keyframes pulse {
            0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
            70% { transform: scale(1); box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }
            100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
        }

        .main-container {
            max-width: 1300px;
            margin: 2.5rem auto 0 auto;
            padding: 0 1.5rem;
            display: grid;
            grid-template-columns: 1.5fr 1fr;
            gap: 2rem;
        }

        @media (max-width: 1024px) {
            .main-container {
                grid-template-columns: 1fr;
            }
        }

        .card {
            background: var(--bg-card);
            backdrop-filter: blur(12px);
            border: 1px solid var(--border-color);
            border-radius: 16px;
            padding: 1.75rem;
            margin-bottom: 2rem;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.2);
        }

        .card-title {
            font-family: 'Outfit', sans-serif;
            font-size: 1.25rem;
            font-weight: 700;
            margin-bottom: 1.25rem;
            color: #ffffff;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        /* Drop Zone */
        .drop-zone {
            border: 2px dashed rgba(0, 242, 254, 0.25);
            border-radius: 12px;
            padding: 2.5rem 1.5rem;
            text-align: center;
            cursor: pointer;
            transition: all 0.3s ease;
            background: rgba(0, 242, 254, 0.02);
            position: relative;
        }

        .drop-zone:hover, .drop-zone.dragover {
            border-color: var(--accent-cyan);
            background: rgba(0, 242, 254, 0.05);
            box-shadow: 0 0 15px rgba(0, 242, 254, 0.1);
        }

        .drop-zone svg {
            width: 48px;
            height: 48px;
            fill: none;
            stroke: var(--text-secondary);
            stroke-width: 1.5;
            margin-bottom: 1rem;
            transition: all 0.3s ease;
        }

        .drop-zone:hover svg {
            stroke: var(--accent-cyan);
            transform: translateY(-4px);
        }

        .drop-zone p {
            font-size: 1rem;
            font-weight: 500;
            margin-bottom: 0.5rem;
        }

        .drop-zone .file-limits {
            font-size: 0.75rem;
            color: var(--text-secondary);
        }

        /* Upload list */
        .upload-list {
            margin-top: 1rem;
            display: flex;
            flex-direction: column;
            gap: 0.5rem;
        }

        .upload-item {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid var(--border-color);
            border-radius: 8px;
            padding: 0.75rem 1rem;
            display: flex;
            flex-direction: column;
            gap: 0.4rem;
        }

        .upload-item-header {
            display: flex;
            justify-content: space-between;
            font-size: 0.85rem;
        }

        .upload-item-name {
            font-weight: 500;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 70%;
        }

        .upload-item-percent {
            color: var(--accent-cyan);
            font-weight: 600;
        }

        .upload-progress-container {
            width: 100%;
            height: 4px;
            background: rgba(255, 255, 255, 0.05);
            border-radius: 2px;
            overflow: hidden;
        }

        .upload-progress-bar {
            height: 100%;
            width: 0%;
            background: var(--accent-glow);
            transition: width 0.1s ease;
        }

        /* File lists */
        .file-list-container {
            max-height: 250px;
            overflow-y: auto;
            border: 1px solid var(--border-color);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.15);
            padding: 0.5rem;
        }

        .file-item {
            display: flex;
            align-items: center;
            padding: 0.6rem 0.75rem;
            border-radius: 6px;
            transition: background 0.2s;
            font-size: 0.9rem;
            gap: 0.75rem;
        }

        .file-item:hover {
            background: rgba(255, 255, 255, 0.04);
        }

        .file-item input[type="radio"], .file-item input[type="checkbox"] {
            accent-color: var(--accent-cyan);
            width: 16px;
            height: 16px;
            cursor: pointer;
        }

        .file-info {
            display: flex;
            flex-direction: column;
            flex-grow: 1;
            min-width: 0;
        }

        .file-name {
            font-weight: 500;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .file-meta {
            font-size: 0.75rem;
            color: var(--text-secondary);
            display: flex;
            gap: 0.75rem;
        }

        .file-thumbnail {
            width: 36px;
            height: 36px;
            border-radius: 4px;
            object-fit: cover;
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid var(--border-color);
        }

        .delete-btn {
            background: transparent;
            border: none;
            color: var(--text-secondary);
            cursor: pointer;
            padding: 4px;
            border-radius: 4px;
            display: flex;
            align-items: center;
            justify-content: center;
            opacity: 0.6;
            transition: all 0.2s;
        }

        .delete-btn:hover {
            color: var(--error);
            background: rgba(239, 68, 68, 0.1);
            opacity: 1;
        }

        /* Video Area */
        .video-item {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 0.75rem 1rem;
            border: 1px solid var(--border-color);
            border-radius: 8px;
            background: rgba(255, 255, 255, 0.02);
            margin-bottom: 0.5rem;
        }

        .video-item:hover {
            background: rgba(255, 255, 255, 0.04);
            border-color: rgba(0, 242, 254, 0.15);
        }

        .video-actions {
            display: flex;
            gap: 0.5rem;
        }

        .action-btn {
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid var(--border-color);
            color: var(--text-primary);
            padding: 0.4rem 0.8rem;
            border-radius: 6px;
            font-size: 0.8rem;
            cursor: pointer;
            font-weight: 500;
            display: flex;
            align-items: center;
            gap: 0.35rem;
            text-decoration: none;
            transition: all 0.2s;
        }

        .action-btn:hover {
            background: rgba(0, 242, 254, 0.1);
            border-color: var(--accent-cyan);
            color: #ffffff;
        }

        .action-btn.play-btn {
            background: rgba(0, 242, 254, 0.08);
            border-color: rgba(0, 242, 254, 0.2);
            color: var(--accent-cyan);
        }

        .action-btn.play-btn:hover {
            background: var(--accent-glow);
            color: #0b0f19;
            box-shadow: 0 0 10px rgba(0, 242, 254, 0.3);
        }

        /* Form elements */
        .form-group {
            margin-bottom: 1.25rem;
        }

        .form-label {
            display: block;
            font-size: 0.85rem;
            font-weight: 600;
            margin-bottom: 0.5rem;
            color: var(--text-primary);
        }

        select, input[type="text"] {
            width: 100%;
            background: rgba(0, 0, 0, 0.2);
            border: 1px solid var(--border-color);
            color: #ffffff;
            padding: 0.75rem 1rem;
            border-radius: 8px;
            font-family: inherit;
            font-size: 0.9rem;
            outline: none;
            transition: border 0.2s;
        }

        select:focus, input[type="text"]:focus {
            border-color: var(--accent-cyan);
        }

        .range-container {
            display: flex;
            align-items: center;
            gap: 1rem;
        }

        input[type="range"] {
            flex-grow: 1;
            accent-color: var(--accent-cyan);
            cursor: pointer;
        }

        .range-val {
            font-family: monospace;
            font-size: 0.9rem;
            background: rgba(255, 255, 255, 0.05);
            padding: 0.2rem 0.5rem;
            border-radius: 4px;
            min-width: 30px;
            text-align: center;
        }

        .color-picker-wrapper {
            display: flex;
            gap: 0.75rem;
            align-items: center;
        }

        input[type="color"] {
            border: none;
            width: 36px;
            height: 36px;
            border-radius: 6px;
            cursor: pointer;
            background: none;
        }

        /* Start button */
        .start-btn {
            width: 100%;
            padding: 1rem;
            background: var(--accent-glow);
            border: none;
            color: #0b0f19;
            font-weight: 700;
            font-size: 1rem;
            font-family: 'Outfit', sans-serif;
            border-radius: 8px;
            cursor: pointer;
            transition: all 0.3s ease;
            box-shadow: 0 4px 20px rgba(0, 242, 254, 0.15);
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 0.5rem;
        }

        .start-btn:hover:not(:disabled) {
            transform: translateY(-2px);
            box-shadow: 0 6px 25px rgba(0, 242, 254, 0.3);
            filter: brightness(1.1);
        }

        .start-btn:disabled {
            background: var(--text-secondary);
            cursor: not-allowed;
            transform: none;
            box-shadow: none;
            opacity: 0.5;
        }

        /* Progress Card */
        .progress-card {
            border: 1px solid rgba(0, 242, 254, 0.2);
            background: rgba(0, 242, 254, 0.02);
            display: none;
        }

        .progress-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 0.75rem;
        }

        .progress-title {
            font-weight: 600;
            color: var(--accent-cyan);
            font-size: 1.1rem;
        }

        .progress-stat {
            font-size: 0.85rem;
            color: var(--text-secondary);
        }

        .progress-filename {
            font-size: 0.9rem;
            font-weight: 500;
            margin-bottom: 1rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            color: #ffffff;
        }

        .conversion-bar-container {
            width: 100%;
            height: 8px;
            background: rgba(255, 255, 255, 0.05);
            border-radius: 4px;
            overflow: hidden;
            margin-bottom: 1rem;
        }

        .conversion-bar {
            height: 100%;
            width: 0%;
            background: var(--accent-glow);
            box-shadow: 0 0 10px rgba(0, 242, 254, 0.5);
            transition: width 0.3s ease;
        }

        .stats-grid {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 1rem;
            margin-bottom: 1.5rem;
        }

        .stat-box {
            background: rgba(0, 0, 0, 0.2);
            padding: 0.5rem 0.75rem;
            border-radius: 6px;
            border: 1px solid var(--border-color);
            text-align: center;
        }

        .stat-label {
            font-size: 0.7rem;
            color: var(--text-secondary);
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-bottom: 0.25rem;
        }

        .stat-value {
            font-size: 0.95rem;
            font-weight: 600;
            font-family: monospace;
            color: #ffffff;
        }

        .cancel-btn {
            width: 100%;
            padding: 0.6rem;
            background: rgba(239, 68, 68, 0.1);
            border: 1px solid rgba(239, 68, 68, 0.3);
            color: var(--error);
            font-weight: 600;
            border-radius: 6px;
            cursor: pointer;
            transition: all 0.2s;
        }

        .cancel-btn:hover {
            background: var(--error);
            color: #ffffff;
        }

        /* Modal Video Preview */
        .modal {
            display: none;
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            background: rgba(0, 0, 0, 0.85);
            backdrop-filter: blur(8px);
            z-index: 1000;
            justify-content: center;
            align-items: center;
        }

        .modal-content {
            background: var(--bg-primary);
            border: 1px solid var(--border-color);
            border-radius: 16px;
            width: 90%;
            max-width: 800px;
            padding: 1.5rem;
            position: relative;
        }

        .modal-close {
            position: absolute;
            top: -40px;
            right: 0;
            background: none;
            border: none;
            color: #ffffff;
            font-size: 2rem;
            cursor: pointer;
        }

        .modal video {
            width: 100%;
            border-radius: 8px;
            aspect-ratio: 16/9;
            background: #000;
        }

        .modal-title {
            font-family: 'Outfit', sans-serif;
            font-size: 1.1rem;
            font-weight: 700;
            margin-top: 1rem;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
    </style>
</head>
<body>

    <header class="header">
        <div class="logo-area">
            <div class="logo-icon">🎙️</div>
            <div class="logo-title">Luna Podcast Studio</div>
        </div>
        <div class="status-badge">
            <span class="pulse-dot"></span>
            伺服器連線中
        </div>
    </header>

    <main class="main-container">
        <!-- Left column: File management -->
        <div class="column-left">
            
            <!-- Upload section -->
            <div class="card">
                <div class="card-title">📤 檔案上傳</div>
                <div class="drop-zone" id="drop-zone">
                    <svg viewBox="0 0 24 24"><path d="M12 4L12 16M12 4L8 8M12 4L16 8M4 17L4 18C4 19.1046 4.89543 20 6 20L18 20C19.1046 20 20 19.1046 20 18L20 17" stroke="currentColor" stroke-linecap="round"/></svg>
                    <p>拖曳 M4A 音檔或背景圖到這裡上傳</p>
                    <div class="file-limits">支援格式: .m4a, .mp3, .wav, .png, .jpg, .webp</div>
                    <input type="file" id="file-input" multiple style="display: none;">
                </div>
                <div class="upload-list" id="upload-list"></div>
            </div>

            <!-- Library section -->
            <div class="card">
                <div class="card-title">🖼️ 背景圖片庫</div>
                <div class="file-list-container" id="images-container">
                    <div style="padding: 1rem; color: var(--text-secondary); text-align: center;">掃描中...</div>
                </div>
                <br>
                <div class="card-title">🎵 語音音檔庫</div>
                <div class="file-list-container" id="audios-container">
                    <div style="padding: 1rem; color: var(--text-secondary); text-align: center;">掃描中...</div>
                </div>
            </div>

            <!-- Videos section -->
            <div class="card">
                <div class="card-title">🎬 輸出影片庫 (YouTube 格式)</div>
                <div id="videos-container">
                    <div style="padding: 1rem; color: var(--text-secondary); text-align: center;">無輸出影片</div>
                </div>
            </div>

        </div>

        <!-- Right column: Settings & Status -->
        <div class="column-right">
            
            <!-- Conversion Status (grows when running) -->
            <div class="card progress-card" id="progress-card">
                <div class="progress-header">
                    <span class="progress-title">⚙️ 影片轉檔中</span>
                    <span class="progress-stat" id="progress-file-index">File 0 of 0</span>
                </div>
                <div class="progress-filename" id="progress-filename">-</div>
                
                <div class="conversion-bar-container">
                    <div class="conversion-bar" id="conversion-bar"></div>
                </div>

                <div class="stats-grid">
                    <div class="stat-box">
                        <div class="stat-label">進度</div>
                        <div class="stat-value" id="stat-percent">0%</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">速度</div>
                        <div class="stat-value" id="stat-speed">0.0x</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">時間</div>
                        <div class="stat-value" id="stat-time">00:00</div>
                    </div>
                </div>

                <button class="cancel-btn" id="cancel-btn">取消轉檔</button>
            </div>

            <!-- Settings -->
            <div class="card">
                <div class="card-title">⚙️ 轉檔設定</div>
                
                <div class="form-group">
                    <label class="form-label">影片解析度 (Resolution)</label>
                    <select id="setting-resolution">
                        <option value="1920x1080" selected>1920x1080 (1080p - 推薦 YouTube)</option>
                        <option value="1280x720">1280x720 (720p - 速度較快)</option>
                        <option value="2560x1440">2560x1440 (2K - 超高畫質)</option>
                    </select>
                </div>

                <div class="form-group">
                    <label class="form-label">每秒幀數 (Frame Rate)</label>
                    <select id="setting-fps">
                        <option value="2" selected>2 fps (極致推薦 - 轉檔快、檔案小)</option>
                        <option value="5">5 fps</option>
                        <option value="10">10 fps (預設值)</option>
                        <option value="15">15 fps</option>
                        <option value="30">30 fps</option>
                    </select>
                </div>

                <div class="form-group">
                    <label class="form-label">選擇片尾曲 (Outro Song)</label>
                    <select id="setting-outro">
                        <option value="">-- 無 --</option>
                    </select>
                </div>

                <div class="form-group">
                    <label class="form-label">影片壓縮率 / 畫質 (CRF)</label>
                    <div class="range-container">
                        <input type="range" id="setting-crf" min="0" max="51" value="18">
                        <span class="range-val" id="crf-val">18</span>
                    </div>
                    <div style="font-size:0.75rem; color: var(--text-secondary); margin-top: 0.25rem;">
                        越低畫質越高。推薦: 18 (高畫質)，23 (中等)，0 (無損但極大)。
                    </div>
                </div>

                <div class="form-group">
                    <label class="form-label">外圍補邊顏色 (Padding Color)</label>
                    <div class="color-picker-wrapper">
                        <input type="color" id="setting-color" value="#000000">
                        <input type="text" id="setting-color-text" value="black" style="flex-grow: 1;">
                    </div>
                </div>

                <button class="start-btn" id="start-btn">
                    <svg style="width:20px; height:20px;" fill="currentColor" viewBox="0 0 24 24"><path d="M8 5V19L19 12L8 5Z"/></svg>
                    開始建立影片
                </button>
            </div>

        </div>
    </main>

    <!-- Video Preview Modal -->
    <div class="modal" id="video-modal">
        <div class="modal-content">
            <button class="modal-close" id="modal-close">&times;</button>
            <video id="preview-video" controls autoplay></video>
            <div class="modal-title" id="modal-title">-</div>
        </div>
    </div>

    <script>
        const dropZone = document.getElementById('drop-zone');
        const fileInput = document.getElementById('file-input');
        const uploadList = document.getElementById('upload-list');
        const imagesContainer = document.getElementById('images-container');
        const audiosContainer = document.getElementById('audios-container');
        const videosContainer = document.getElementById('videos-container');
        const startBtn = document.getElementById('start-btn');
        const progressCard = document.getElementById('progress-card');
        const cancelBtn = document.getElementById('cancel-btn');

        // Color syncing
        const colorPicker = document.getElementById('setting-color');
        const colorText = document.getElementById('setting-color-text');
        
        colorPicker.addEventListener('input', (e) => {
            colorText.value = e.target.value;
        });
        colorText.addEventListener('input', (e) => {
            if (e.target.value.match(/^#[0-9a-fA-F]{6}$/)) {
                colorPicker.value = e.target.value;
            }
        });

        // CRF value syncing
        const crfSlider = document.getElementById('setting-crf');
        const crfVal = document.getElementById('crf-val');
        crfSlider.addEventListener('input', (e) => {
            crfVal.textContent = e.target.value;
        });

        // Drop zone upload triggers
        dropZone.addEventListener('click', () => fileInput.click());
        dropZone.addEventListener('dragover', (e) => {
            e.preventDefault();
            dropZone.classList.add('dragover');
        });
        dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragover'));
        dropZone.addEventListener('drop', (e) => {
            e.preventDefault();
            dropZone.classList.remove('dragover');
            handleUpload(e.dataTransfer.files);
        });
        fileInput.addEventListener('change', () => {
            handleUpload(fileInput.files);
            fileInput.value = ''; // Reset
        });

        function handleUpload(files) {
            Array.from(files).forEach(file => {
                uploadFile(file);
            });
        }

        function uploadFile(file) {
            const itemId = 'upload-' + Date.now() + '-' + Math.random().toString(36).substr(2, 5);
            
            // Create list item UI
            const itemHtml = `
                <div class="upload-item" id="${itemId}">
                    <div class="upload-item-header">
                        <span class="upload-item-name">${file.name}</span>
                        <span class="upload-item-percent" id="${itemId}-percent">0%</span>
                    </div>
                    <div class="upload-progress-container">
                        <div class="upload-progress-bar" id="${itemId}-bar"></div>
                    </div>
                </div>
            `;
            uploadList.insertAdjacentHTML('beforeend', itemHtml);

            // Execute raw PUT/POST body upload
            const xhr = new XMLHttpRequest();
            xhr.open('POST', '/api/upload', true);
            xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
            
            xhr.upload.addEventListener('progress', (e) => {
                if (e.lengthComputable) {
                    const percent = Math.round((e.loaded / e.total) * 100);
                    document.getElementById(`${itemId}-percent`).innerText = percent + '%';
                    document.getElementById(`${itemId}-bar`).style.width = percent + '%';
                }
            });

            xhr.onload = () => {
                if (xhr.status === 200) {
                    // Success
                    setTimeout(() => {
                        const el = document.getElementById(itemId);
                        if (el) el.remove();
                        fetchFiles(); // Refresh file lists
                    }, 1000);
                } else {
                    document.getElementById(`${itemId}-percent`).innerText = '失敗';
                    document.getElementById(`${itemId}-percent`).style.color = 'var(--error)';
                    document.getElementById(`${itemId}-bar`).style.backgroundColor = 'var(--error)';
                }
            };

            xhr.onerror = () => {
                document.getElementById(`${itemId}-percent`).innerText = '錯誤';
                document.getElementById(`${itemId}-percent`).style.color = 'var(--error)';
            };

            xhr.send(file);
        }

        // Fetch files list from backend
        async function fetchFiles() {
            try {
                const response = await fetch('/api/files');
                const data = await response.json();
                
                renderImages(data.images);
                renderAudios(data.audios);
                renderVideos(data.videos);
            } catch (e) {
                console.error("Error fetching files", e);
            }
        }

        function formatBytes(bytes) {
            if (bytes === 0) return '0 Bytes';
            const k = 1024;
            const sizes = ['Bytes', 'KB', 'MB', 'GB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
        }

        function renderImages(images) {
            if (images.length === 0) {
                imagesContainer.innerHTML = '<div style="padding: 1rem; color: var(--text-secondary); text-align: center;">尚未上傳背景圖片</div>';
                return;
            }
            
            let html = '';
            images.forEach((img, index) => {
                const isChecked = index === 0 ? 'checked' : '';
                const fileUrl = `/files/${encodeURIComponent(img.name)}`;
                html += `
                    <div class="file-item">
                        <input type="radio" name="selected-image" value="${img.name}" id="img-${index}" ${isChecked}>
                        <img class="file-thumbnail" src="${fileUrl}" alt="Thumbnail">
                        <div class="file-info">
                            <label class="file-name" for="img-${index}" title="${img.name}">${img.name}</label>
                            <div class="file-meta">
                                <span>大小: ${formatBytes(img.size)}</span>
                            </div>
                        </div>
                        <button class="delete-btn" onclick="deleteFile('${img.name}')" title="刪除檔案">
                            <svg style="width:16px; height:16px;" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" stroke-linecap="round"/></svg>
                        </button>
                    </div>
                `;
            });
            imagesContainer.innerHTML = html;
        }

        function renderAudios(audios) {
            if (audios.length === 0) {
                audiosContainer.innerHTML = '<div style="padding: 1rem; color: var(--text-secondary); text-align: center;">尚未上傳音檔</div>';
                return;
            }

            // Populate outro select
            const outroSelect = document.getElementById('setting-outro');
            const currentSelectedOutro = outroSelect.value;
            let outroHtml = '<option value="">-- 無 --</option>';
            audios.forEach(aud => {
                outroHtml += `<option value="${aud.name}">${aud.name}</option>`;
            });
            outroSelect.innerHTML = outroHtml;
            outroSelect.value = currentSelectedOutro; // Restore selection if still exists
            
            let html = '';
            audios.forEach((aud, index) => {
                html += `
                    <div class="file-item">
                        <input type="checkbox" name="selected-audios" value="${aud.name}" id="aud-${index}">
                        <div class="file-info">
                            <label class="file-name" for="aud-${index}" title="${aud.name}">${aud.name}</label>
                            <div class="file-meta">
                                <span>長度: ${aud.duration}</span>
                                <span>大小: ${formatBytes(aud.size)}</span>
                                <span>格式: ${aud.codec.toUpperCase()}</span>
                            </div>
                        </div>
                        <button class="delete-btn" onclick="deleteFile('${aud.name}')" title="刪除檔案">
                            <svg style="width:16px; height:16px;" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" stroke-linecap="round"/></svg>
                        </button>
                    </div>
                `;
            });
            audiosContainer.innerHTML = html;
        }

        function renderVideos(videos) {
            if (videos.length === 0) {
                videosContainer.innerHTML = '<div style="padding: 1rem; color: var(--text-secondary); text-align: center;">尚未有產出的影片</div>';
                return;
            }
            
            let html = '';
            videos.forEach((vid, index) => {
                const fileUrl = `/files/${encodeURIComponent(vid.name)}`;
                html += `
                    <div class="video-item">
                        <div class="file-info">
                            <span class="file-name" title="${vid.name}">${vid.name}</span>
                            <div class="file-meta">
                                <span>大小: ${formatBytes(vid.size)}</span>
                            </div>
                        </div>
                        <div class="video-actions">
                            <button class="action-btn play-btn" onclick="playVideo('${vid.name}')">
                                <svg style="width:14px; height:14px;" fill="currentColor" viewBox="0 0 24 24"><path d="M8 5V19L19 12L8 5Z"/></svg>
                                播放預覽
                            </button>
                            <a class="action-btn" href="${fileUrl}" download="${vid.name}">
                                <svg style="width:14px; height:14px;" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" stroke-linecap="round"/></svg>
                                下載
                            </a>
                            <button class="delete-btn" onclick="deleteFile('${vid.name}')" title="刪除檔案" style="margin-left: 0.5rem;">
                                <svg style="width:16px; height:16px;" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" stroke-linecap="round"/></svg>
                            </button>
                        </div>
                    </div>
                `;
            });
            videosContainer.innerHTML = html;
        }

        async function deleteFile(filename) {
            if (!confirm(`確定要刪除 ${filename} 嗎？`)) return;
            try {
                const response = await fetch('/api/delete', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ filename })
                });
                const data = await response.json();
                if (data.success) {
                    fetchFiles();
                } else {
                    alert('刪除失敗: ' + data.error);
                }
            } catch (e) {
                alert('刪除時發生錯誤: ' + e);
            }
        }

        // Play video inside modal
        const modal = document.getElementById('video-modal');
        const modalClose = document.getElementById('modal-close');
        const previewVideo = document.getElementById('preview-video');
        const modalTitle = document.getElementById('modal-title');

        function playVideo(name) {
            modalTitle.innerText = name;
            previewVideo.src = `/files/${encodeURIComponent(name)}`;
            modal.style.display = 'flex';
        }

        modalClose.addEventListener('click', () => {
            modal.style.display = 'none';
            previewVideo.pause();
            previewVideo.src = '';
        });

        // Start Conversion
        startBtn.addEventListener('click', async () => {
            // Get selected background image
            const imgRadio = document.querySelector('input[name="selected-image"]:checked');
            if (!imgRadio) {
                alert('請先選擇或上傳一張背景圖片！');
                return;
            }
            
            // Get selected audios
            const checkedAudios = Array.from(document.querySelectorAll('input[name="selected-audios"]:checked'))
                .map(cb => cb.value);
            
            if (checkedAudios.length === 0) {
                alert('請至少選擇一個語音音檔來建立影片！');
                return;
            }

            const payload = {
                image: imgRadio.value,
                audios: checkedAudios,
                resolution: document.getElementById('setting-resolution').value,
                fps: document.getElementById('setting-fps').value,
                crf: document.getElementById('setting-crf').value,
                pad_color: document.getElementById('setting-color-text').value,
                outro: document.getElementById('setting-outro').value || null
            };

            try {
                startBtn.disabled = true;
                const response = await fetch('/api/convert', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const data = await response.json();
                if (data.success) {
                    pollStatus();
                } else {
                    alert('發送轉檔工作失敗: ' + data.error);
                    startBtn.disabled = false;
                }
            } catch (e) {
                alert('連線伺服器失敗: ' + e);
                startBtn.disabled = false;
            }
        });

        // Cancel Job
        cancelBtn.addEventListener('click', async () => {
            if (!confirm('確定要取消目前的轉檔工作嗎？')) return;
            try {
                await fetch('/api/cancel', { method: 'POST' });
            } catch (e) {
                console.error("Cancel failed", e);
            }
        });

        // Poll conversion status
        async function pollStatus() {
            try {
                const response = await fetch('/api/status');
                const data = await response.json();
                
                if (data.status === 'running') {
                    const job = data.job;
                    progressCard.style.display = 'block';
                    startBtn.disabled = true;
                    
                    const processedCount = job.completed_files.length + job.failed_files.length;
                    document.getElementById('progress-file-index').innerText = `檔案 ${processedCount + 1} / ${job.total_files}`;
                    document.getElementById('progress-filename').innerText = job.current_audio;
                    
                    const percent = Math.round(job.progress);
                    document.getElementById('conversion-bar').style.width = percent + '%';
                    document.getElementById('stat-percent').innerText = percent + '%';
                    document.getElementById('stat-speed').innerText = job.speed;
                    document.getElementById('stat-time').innerText = `${job.time_elapsed} / ${job.time_total}`;
                    
                    // Keep polling
                    setTimeout(pollStatus, 800);
                } else {
                    // Idle
                    progressCard.style.display = 'none';
                    startBtn.disabled = false;
                    fetchFiles(); // Update video list in case new ones were created
                }
            } catch (e) {
                console.error("Polling error", e);
                setTimeout(pollStatus, 2000);
            }
        }

        // Init
        fetchFiles();
        pollStatus(); // Start checking if server was already processing
    </script>
</body>
</html>
"""

def main():
    check_dependencies()
    
    server_address = ('', PORT)
    httpd = HTTPServer(server_address, PodcastRequestHandler)
    
    print("\n" + "="*50)
    print(f"🎙️  Luna Podcast Video Studio Web Server is running!")
    print(f"🔗  Access Web UI in your browser at: http://localhost:{PORT}")
    print(f"📂  Working directory: {os.getcwd()}")
    print("="*50 + "\n")
    print("Press Ctrl+C to stop the server.")
    
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        manager.cancel_active()
        httpd.server_close()
        print("Goodbye!")
        sys.exit(0)

def check_dependencies():
    for cmd in ['ffmpeg', 'ffprobe']:
        if shutil.which(cmd) is None:
            print(f"Error: '{cmd}' is not installed on this system.")
            sys.exit(1)

if __name__ == '__main__':
    main()
