"""Manual loopback fixture for gesture routing without a controller."""
import argparse
from contextlib import suppress
import json
from pathlib import Path
import socket
import threading
import time
import uuid


class Simulator:
    def __init__(self, config):
        self.device = config["device_id"]
        self.boot = uuid.uuid4().hex
        self.session = self.lease = self.command_id = ""
        self.armed = False
        self.seq = 0
        self.last = 0
        self.lock = threading.RLock()
        self.config = config
        self.connection = None
        self.worker = None

    def disconnected(self,*args):
        with self.lock:
            self.armed=False
            self.session=self.lease=self.command_id=""

    def publish(self,kind,gesture=None):
        with self.lock:
            self.seq+=1
            doc=dict(kind=kind, v=1,device_id=self.device,boot_id=self.boot,seq=self.seq,
                session=self.session,lease=self.lease,armed=self.armed,online=True,
                command_id=self.command_id,model_version="MANUAL-FIXTURE",synthetic=True)
            if gesture:doc["gesture"]=gesture
            if self.connection is not None:
                self.connection.sendall((json.dumps(doc) + "\n").encode())

    def control(self, line):
        try:
            doc = json.loads(line)
            if doc["v"] != 1 or doc["device_id"] != self.device:
                return
            with self.lock:
                if doc["session"]!=self.session:
                    self.armed=False
                    self.command_id=""
                self.session,self.lease=doc["session"],doc["lease"]
                self.last=time.monotonic()
                command=doc.get("command")
                if command and command["id"]!=self.command_id:
                    if type(command["armed"]) is not bool:return
                    self.command_id,self.armed=command["id"],command["armed"]
                self.publish("status")
        except (ValueError,TypeError,KeyError):return

    def gesture(self,label):
        with self.lock:
            if time.monotonic()-self.last>1.2:
                self.disconnected()
                return
            if label=="twist":self.armed=not self.armed
            self.publish("events",label)

    def run(self):
        try:
            with self.connection.makefile("rb") as stream:
                for line in stream:
                    self.control(line)
        except OSError:
            pass
        finally:
            self.disconnected()

    def start(self):
        self.connection = socket.create_connection((self.config.get("bind", "127.0.0.1"),
                                                    self.config.get("port", 8765)), timeout=2)
        self.connection.settimeout(None)
        self.worker = threading.Thread(target=self.run)
        self.worker.start()

    def close(self):
        if self.connection is not None:
            with suppress(OSError):
                self.connection.shutdown(socket.SHUT_RDWR)
            self.worker.join()
            self.connection.close()
            self.connection = self.worker = None


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--config",default="monitoring/config.example.json")
    args=parser.parse_args()
    sim=Simulator(json.loads(Path(args.config).read_text()))
    sim.start()
    try:
        print("MANUAL FIXTURE: type twist, swipe_left, swipe_right, other; Ctrl+C exits")
        while True:
            label=input("> ").strip()
            if label in ("twist","swipe_left","swipe_right","other"):sim.gesture(label)
    except (KeyboardInterrupt,EOFError):pass
    finally:sim.close()


if __name__=="__main__":main()
