"""Minimal V4L2 mmap capture (MJPEG) with no extra dependencies.

Batocera's OpenCV has no V4L2 backend and its GStreamer backend fails to start
for these UVC cameras, so we talk to the kernel directly and decode with cv2.
"""
import ctypes
import fcntl
import mmap
import os
import select
import struct

import io

import cv2
import numpy as np
from PIL import Image


def _decode_jpeg(data, gray):
    # Batocera's OpenCV is built without a JPEG codec, so decode with PIL.
    try:
        im = Image.open(io.BytesIO(data))
        im.draft("L" if gray else "RGB", im.size)
        im = im.convert("L" if gray else "RGB")
    except Exception:
        return None
    a = np.asarray(im)
    return a if gray else a[:, :, ::-1].copy()

# --- ioctl number helpers -------------------------------------------------
_IOC_NRBITS, _IOC_TYPEBITS, _IOC_SIZEBITS = 8, 8, 14
_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = _IOC_NRSHIFT + _IOC_NRBITS
_IOC_SIZESHIFT = _IOC_TYPESHIFT + _IOC_TYPEBITS
_IOC_DIRSHIFT = _IOC_SIZESHIFT + _IOC_SIZEBITS
_IOC_WRITE, _IOC_READ = 1, 2


def _IOC(d, t, nr, size):
    return (d << _IOC_DIRSHIFT) | (ord(t) << _IOC_TYPESHIFT) | (nr << _IOC_NRSHIFT) | (size << _IOC_SIZESHIFT)


def _IOWR(t, nr, size):
    return _IOC(_IOC_READ | _IOC_WRITE, t, nr, size)


def _IOW(t, nr, size):
    return _IOC(_IOC_WRITE, t, nr, size)


V4L2_BUF_TYPE_VIDEO_CAPTURE = 1
V4L2_MEMORY_MMAP = 1
V4L2_FIELD_ANY = 0
V4L2_CTRL_CLASS_CAMERA = 0x009A0000


def fourcc(s):
    return ord(s[0]) | (ord(s[1]) << 8) | (ord(s[2]) << 16) | (ord(s[3]) << 24)


class v4l2_pix_format(ctypes.Structure):
    _fields_ = [("width", ctypes.c_uint32), ("height", ctypes.c_uint32),
                ("pixelformat", ctypes.c_uint32), ("field", ctypes.c_uint32),
                ("bytesperline", ctypes.c_uint32), ("sizeimage", ctypes.c_uint32),
                ("colorspace", ctypes.c_uint32), ("priv", ctypes.c_uint32),
                ("flags", ctypes.c_uint32), ("ycbcr_enc", ctypes.c_uint32),
                ("quantization", ctypes.c_uint32), ("xfer_func", ctypes.c_uint32)]


class _fmt_union(ctypes.Union):
    _fields_ = [("pix", v4l2_pix_format), ("raw_data", ctypes.c_uint8 * 200)]
    _pack_ = 8


class v4l2_format(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("_pad", ctypes.c_uint32), ("fmt", _fmt_union)]


class v4l2_requestbuffers(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint32), ("type", ctypes.c_uint32),
                ("memory", ctypes.c_uint32), ("capabilities", ctypes.c_uint32),
                ("flags", ctypes.c_uint8), ("reserved", ctypes.c_uint8 * 3)]


class timeval(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_long)]


class v4l2_timecode(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("frames", ctypes.c_uint8), ("seconds", ctypes.c_uint8),
                ("minutes", ctypes.c_uint8), ("hours", ctypes.c_uint8),
                ("userbits", ctypes.c_uint8 * 4)]


class _buf_m(ctypes.Union):
    _fields_ = [("offset", ctypes.c_uint32), ("userptr", ctypes.c_ulong),
                ("planes", ctypes.c_void_p), ("fd", ctypes.c_int32)]


class v4l2_buffer(ctypes.Structure):
    _fields_ = [("index", ctypes.c_uint32), ("type", ctypes.c_uint32),
                ("bytesused", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("field", ctypes.c_uint32), ("timestamp", timeval),
                ("timecode", v4l2_timecode), ("sequence", ctypes.c_uint32),
                ("memory", ctypes.c_uint32), ("m", _buf_m),
                ("length", ctypes.c_uint32), ("reserved2", ctypes.c_uint32),
                ("request_fd", ctypes.c_int32)]


class v4l2_fract(ctypes.Structure):
    _fields_ = [("numerator", ctypes.c_uint32), ("denominator", ctypes.c_uint32)]


class v4l2_captureparm(ctypes.Structure):
    _fields_ = [("capability", ctypes.c_uint32), ("capturemode", ctypes.c_uint32),
                ("timeperframe", v4l2_fract), ("extendedmode", ctypes.c_uint32),
                ("readbuffers", ctypes.c_uint32), ("reserved", ctypes.c_uint32 * 4)]


class _parm_union(ctypes.Union):
    _fields_ = [("capture", v4l2_captureparm), ("raw_data", ctypes.c_uint8 * 200)]


class v4l2_streamparm(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("parm", _parm_union)]


class v4l2_control(ctypes.Structure):
    _fields_ = [("id", ctypes.c_uint32), ("value", ctypes.c_int32)]


VIDIOC_S_FMT = _IOWR('V', 5, ctypes.sizeof(v4l2_format))
VIDIOC_REQBUFS = _IOWR('V', 8, ctypes.sizeof(v4l2_requestbuffers))
VIDIOC_QUERYBUF = _IOWR('V', 9, ctypes.sizeof(v4l2_buffer))
VIDIOC_QBUF = _IOWR('V', 15, ctypes.sizeof(v4l2_buffer))
VIDIOC_DQBUF = _IOWR('V', 17, ctypes.sizeof(v4l2_buffer))
VIDIOC_STREAMON = _IOW('V', 18, ctypes.sizeof(ctypes.c_int))
VIDIOC_STREAMOFF = _IOW('V', 19, ctypes.sizeof(ctypes.c_int))
VIDIOC_S_PARM = _IOWR('V', 22, ctypes.sizeof(v4l2_streamparm))
VIDIOC_S_CTRL = _IOWR('V', 28, ctypes.sizeof(v4l2_control))

# common control ids
CID_EXPOSURE_AUTO = 0x009A0901
CID_EXPOSURE_ABSOLUTE = 0x009A0902
CID_GAIN = 0x00980913
CID_BRIGHTNESS = 0x00980900


def find_device(name):
    """Return /dev/videoN for the first capture node whose name contains `name`."""
    base = "/sys/class/video4linux"
    for entry in sorted(os.listdir(base), key=lambda s: int(s[5:]) if s[5:].isdigit() else 999):
        try:
            with open(os.path.join(base, entry, "name")) as f:
                n = f.read().strip()
            with open(os.path.join(base, entry, "index")) as f:
                idx = int(f.read().strip())
        except OSError:
            continue
        if name in n and idx == 0:
            return "/dev/" + entry
    return None


class Camera:
    def __init__(self, path, width=640, height=480, fps=60, fmt="MJPG", nbuf=4):
        self.path = path
        self.width, self.height = width, height
        self.fmt = fmt
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        f = v4l2_format()
        f.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        f.fmt.pix.width, f.fmt.pix.height = width, height
        f.fmt.pix.pixelformat = fourcc(fmt)
        f.fmt.pix.field = V4L2_FIELD_ANY
        fcntl.ioctl(self.fd, VIDIOC_S_FMT, f)
        self.width, self.height = f.fmt.pix.width, f.fmt.pix.height
        p = v4l2_streamparm()
        p.type = V4L2_BUF_TYPE_VIDEO_CAPTURE
        p.parm.capture.timeperframe.numerator = 1
        p.parm.capture.timeperframe.denominator = fps
        try:
            fcntl.ioctl(self.fd, VIDIOC_S_PARM, p)
        except OSError:
            pass
        req = v4l2_requestbuffers()
        req.count, req.type, req.memory = nbuf, V4L2_BUF_TYPE_VIDEO_CAPTURE, V4L2_MEMORY_MMAP
        fcntl.ioctl(self.fd, VIDIOC_REQBUFS, req)
        self.bufs = []
        for i in range(req.count):
            b = v4l2_buffer()
            b.index, b.type, b.memory = i, V4L2_BUF_TYPE_VIDEO_CAPTURE, V4L2_MEMORY_MMAP
            fcntl.ioctl(self.fd, VIDIOC_QUERYBUF, b)
            m = mmap.mmap(self.fd, b.length, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=b.m.offset)
            self.bufs.append(m)
            fcntl.ioctl(self.fd, VIDIOC_QBUF, b)
        fcntl.ioctl(self.fd, VIDIOC_STREAMON, ctypes.c_int(V4L2_BUF_TYPE_VIDEO_CAPTURE))

    def set_ctrl(self, cid, value):
        c = v4l2_control(cid, int(value))
        try:
            fcntl.ioctl(self.fd, VIDIOC_S_CTRL, c)
            return True
        except OSError:
            return False

    def read_raw(self, timeout=1.0):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return None
        b = v4l2_buffer()
        b.type, b.memory = V4L2_BUF_TYPE_VIDEO_CAPTURE, V4L2_MEMORY_MMAP
        try:
            fcntl.ioctl(self.fd, VIDIOC_DQBUF, b)
        except BlockingIOError:
            return None
        data = bytes(self.bufs[b.index][:b.bytesused])
        fcntl.ioctl(self.fd, VIDIOC_QBUF, b)
        return data

    def read_latest(self, timeout=1.0):
        """Dequeue everything ready and return only the newest frame (low latency)."""
        data = self.read_raw(timeout)
        while data is not None:
            nxt = self.read_raw(0)
            if nxt is None:
                break
            data = nxt
        return data

    def read_gray(self, timeout=1.0):
        data = self.read_latest(timeout)
        if data is None:
            return None
        if self.fmt == "MJPG":
            return _decode_jpeg(data, True)
        yuyv = np.frombuffer(data, np.uint8)[: self.width * self.height * 2].reshape(self.height, self.width, 2)
        return cv2.cvtColor(yuyv, cv2.COLOR_YUV2GRAY_YUYV)

    def read_bgr(self, timeout=1.0):
        data = self.read_latest(timeout)
        if data is None:
            return None
        if self.fmt == "MJPG":
            return _decode_jpeg(data, False)
        yuyv = np.frombuffer(data, np.uint8)[: self.width * self.height * 2].reshape(self.height, self.width, 2)
        return cv2.cvtColor(yuyv, cv2.COLOR_YUV2BGR_YUYV)

    def close(self):
        try:
            fcntl.ioctl(self.fd, VIDIOC_STREAMOFF, ctypes.c_int(V4L2_BUF_TYPE_VIDEO_CAPTURE))
        except OSError:
            pass
        for m in self.bufs:
            m.close()
        os.close(self.fd)


if __name__ == "__main__":
    import sys
    import time
    name = sys.argv[1] if len(sys.argv) > 1 else "WF IR"
    dev = find_device(name)
    print("device", dev)
    cam = Camera(dev)
    t, n, img = time.time(), 0, None
    while time.time() - t < 3:
        g = cam.read_bgr()
        if g is not None:
            n += 1
            img = g
    print("fps", round(n / 3, 1), None if img is None else (img.shape, round(float(img.mean()), 1), int(img.max())))
    if img is not None and len(sys.argv) > 2:
        Image.fromarray(img[:, :, ::-1]).save(sys.argv[2])
    cam.close()
