"""Run live gesture recognition and presentation output without a dashboard."""
import argparse
from pathlib import Path
import signal
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from monitoring.dashboard import controller_transport, lock_controller, start_transport
from monitoring.event_router import PresentationMode
from monitoring.live import ROOT
from monitoring.six_seven import SixSevenOverlay


class Deployment:
    def __init__(self, router, monitor, flash, report):
        self.router, self.monitor = router, monitor
        self.flash, self.report = flash, report
        self.last_prediction = 0
        self.presentation_mode = PresentationMode()
        self.connection = None
        self.transport = "USB"
        self.live_transport = self.transport
        self.router.local_inference = True
        self.router.disable_keyboard_on_disconnect = True

    def set_transport(self, name):
        with self.router.lock:
            self.transport = name

    def poll(self):
        with self.monitor.lock, self.router.lock:
            live, host = self.monitor.snapshot(), self.router.snapshot()
            online = live["online"] and host["online"]
            if online:
                self.live_transport = self.transport
            transport = self.live_transport
            mode = self.presentation_mode
            was_enabled = mode.enabled
            mode.observe_connection(online, self.router.clock())
            availability_changed = online != (self.connection is not None)
            connection = (host["session"], live["inference_generation"]) if online else None
            link_changed = connection != self.connection
            if link_changed or not online:
                self.connection = connection
                self.router.local_armed = online and mode.enabled
                self.router.keyboard.enabled = self.router.local_armed and sys.platform == "win32"
            predicted_at = live["predicted_at"]
            label = live["prediction"] if online and not link_changed and predicted_at != self.last_prediction else "Idle"
            self.last_prediction = predicted_at
            detail = ""
            if label not in ("Idle", "Other"):
                outcome = self.router.local_gesture(label.lower().replace(" ", "_"))
                if outcome == "executed":
                    self.monitor.rearm_after_key()
                elif outcome == "mode-change":
                    mode.enabled = self.router.local_armed
                    self.router.keyboard.enabled = mode.enabled and sys.platform == "win32"
                elif outcome == "input-error":
                    mode.enabled = False
                    detail = " | Could not send a key"
        status = f"Presentation mode {'on' if mode.enabled else 'off'}"
        if label != "Idle":
            self.report(f"{label} | {status}{detail} | {transport}")
        elif availability_changed:
            link = "Connected | Live telemetry" if online else (
                f"{time.strftime('%Y-%m-%d %H:%M:%S')} | Disconnected | Waiting for connection")
            self.report(f"{link} | {status} | {transport}")
        elif was_enabled and not mode.enabled:
            self.report(f"Controller offline for 60 seconds | {status} | {transport}")
        if label == "67":
            self.flash()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Use this device and Wi-Fi configuration")
    parser.add_argument("--serial", nargs="?", const="auto", metavar="PORT",
                        help="Use USB directly, with an optional port such as COM5")
    parser.add_argument("--model", type=Path, default=ROOT / "models/FINAL/best.pkl",
                        help="Load a trusted production model from the models folder")
    args = parser.parse_args(argv)
    try:
        router, monitor, usb, networks = controller_transport(args.config, args.serial)
        monitor.load_model(args.model)
        if monitor.synthetic_model:
            raise ValueError("Choose a production model for deployment")
        controller_lock = lock_controller(router.device_id)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))

    print(f"Waiting for connection | {monitor.model_path.name} loaded | Presentation mode off", flush=True)
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    overlay = SixSevenOverlay()
    deployment = Deployment(router, monitor, overlay.flash, lambda label: print(label, flush=True))
    timer = QTimer()
    timer.timeout.connect(deployment.poll)
    previous_handler = signal.signal(signal.SIGINT, lambda *_: app.quit())
    worker = start_transport(networks, usb, monitor, deployment.set_transport, wifi_timeout=3)
    try:
        timer.start(50)
        return app.exec()
    finally:
        timer.stop()
        signal.signal(signal.SIGINT, previous_handler)
        with router.lock:
            router.keyboard.enabled = False
        usb.close()
        worker.join()
        monitor.clear_model()
        controller_lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
# Generated by Codex
