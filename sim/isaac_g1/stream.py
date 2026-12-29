"""WebRTC livestream settings. Kit reads them at start-up only, so they go in as argv."""
import socket


def local_ip(probe):
    """The address this host uses to reach `probe`. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((probe, 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"  # offline: a client on this machine still works


class WebRtcStream:
    def __init__(self, *, public_ip, route_probe, signal_port, media_port):
        self.ip = public_ip or local_ip(route_probe)
        self.signal_port, self.media_port = signal_port, media_port

    def kit_args(self):
        base = "--/exts/omni.kit.livestream.app/primaryStream"
        return [f"{base}/publicIp={self.ip}", f"{base}/signalPort={self.signal_port}",
                f"{base}/streamPort={self.media_port}", f"{base}/streamType=webrtc"]

    def __str__(self):
        return f"{self.ip} ({self.signal_port}/tcp, {self.media_port}/udp)"
