"""
Reading frames from a camera.

VideoSource runs in its own thread and always keeps only the NEWEST frame.
That way the analysis never falls behind the live stream: if the analysis is
slow, old frames are simply skipped (that is what a real CCTV system does).

  source = "rtsp" : read rtsp://.../<stream>  (the fake IP camera)
                    if it fails 3 times we fall back to reading the file
  source = "file" : read the mp4 file directly, at its normal speed, looping
"""
import os
import threading
import time

import cv2
import numpy as np

# Use TCP for RTSP (more reliable than UDP on a laptop) and hide ffmpeg chatter.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")


class VideoSource(threading.Thread):
    def __init__(self, rtsp_url, file_path, prefer="rtsp", size=(1280, 720)):
        super().__init__(daemon=True)
        self.rtsp_url, self.file_path, self.size = rtsp_url, str(file_path), size
        self.mode = prefer               # "rtsp" or "file"
        self.fell_back = False
        self.connected = False
        self._frame, self._frame_no = None, 0
        self._lock = threading.Lock()
        self._stop = False
        # freeze detection
        self._last_thumb, self.last_change = None, time.time()
        self.fps_in = 0.0

    # ---- public -------------------------------------------------------
    def latest(self):
        """(frame_number, frame) of the newest frame, or (0, None)."""
        with self._lock:
            return self._frame_no, self._frame

    def stop(self):
        self._stop = True

    # ---- thread -------------------------------------------------------
    def run(self):
        failures = 0
        while not self._stop:
            url = self.rtsp_url if self.mode == "rtsp" else self.file_path
            cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
            if not cap.isOpened():
                self.connected = False
                failures += 1
                if self.mode == "rtsp" and failures >= 3:
                    print(f"[source] RTSP not reachable ({self.rtsp_url}), falling back to file")
                    self.mode, self.fell_back = "file", True
                time.sleep(2)
                continue
            failures = 0
            self.connected = True
            self._read_loop(cap)
            cap.release()
            self.connected = False

    def _read_loop(self, cap):
        file_mode = self.mode == "file"
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        frame_gap = 1.0 / fps
        next_time = time.time()
        count, t0 = 0, time.time()
        while not self._stop:
            ok, frame = cap.read()
            if not ok:
                if file_mode:                       # end of file -> loop
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                return                              # stream dropped -> reconnect
            if frame.shape[1] != self.size[0] or frame.shape[0] != self.size[1]:
                frame = cv2.resize(frame, self.size)
            self._check_frozen(frame)
            with self._lock:
                self._frame = frame
                self._frame_no += 1
            count += 1
            if time.time() - t0 >= 2:
                self.fps_in = count / (time.time() - t0)
                count, t0 = 0, time.time()
            if file_mode:                           # play the file at normal speed
                next_time += frame_gap
                delay = next_time - time.time()
                if delay > 0:
                    time.sleep(delay)
                else:
                    next_time = time.time()

    def _check_frozen(self, frame):
        thumb = cv2.cvtColor(cv2.resize(frame, (64, 36)), cv2.COLOR_BGR2GRAY).astype(np.int16)
        # a frozen stream repeats the exact same picture, so even a tiny change counts as "alive"
        if self._last_thumb is None or np.abs(thumb - self._last_thumb).mean() > 0.05:
            self.last_change = time.time()
        self._last_thumb = thumb

    def seconds_unchanged(self):
        return time.time() - self.last_change
