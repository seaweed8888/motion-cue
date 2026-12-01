# Optional Kubernetes deployment

Windows runs the sole control agent (`python -m monitoring.app --enable-keyboard`).
Its browser may be closed. Do not also run the native studio for that device.
The backend uses `role: backend` and never creates device leases or injects keys.
ESP32 recognition and model training remain outside Kubernetes.

The agent publishes bounded history and acknowledged state on
`motioncue/<device_id>/host-state` every 400 ms. The backend forwards mode and
mapping requests on `host-request`. Requests echo a single-use token, expire
at the agent after 1.2 seconds, and are never retained or retried. HTTP success
means submitted. The dashboard shows pending mode changes until the device
acknowledges the matching command. It reports unconfirmed requests after three
seconds. A second request using the same token receives HTTP 409 and can be
retried after the next state refresh.
Agent disconnect invalidates tokens and disarms the controller. Backend failure
does not interrupt slide control. Agent state/history/mappings remain in memory.

## Local setup

Install Docker, kind and kubectl. From the repository root:

```powershell
kind create cluster --name motioncue
docker build -f monitoring/deploy/Dockerfile -t motioncue-backend:v1 .
kind load docker-image motioncue-backend:v1 --name motioncue
```

Prepare three local broker configuration files outside the repository:
`mosquitto.conf`, `passwords`, and `acl`. Create the password file with
`mosquitto_passwd` for users `agent`, `backend`, and `device`.

```text
listener 1883
allow_anonymous false
password_file /mosquitto/config/passwords
acl_file /mosquitto/config/acl
persistence false
```

ACL example for controller01:

```text
user agent
topic read motioncue/controller01/status
topic read motioncue/controller01/events
topic read motioncue/controller01/host-request
topic write motioncue/controller01/control
topic write motioncue/controller01/host-state
user backend
topic read motioncue/controller01/host-state
topic write motioncue/controller01/host-request
user device
topic read motioncue/controller01/control
topic write motioncue/controller01/status
topic write motioncue/controller01/events
topic write motioncue/controller01/telemetry
```

Create the broker Secret from those files, then deploy:

```powershell
kubectl create secret generic motioncue-broker --from-file=mosquitto.conf --from-file=passwords --from-file=acl
kubectl apply -f monitoring/deploy/broker.yaml
```

Create a private `config.json` outside the repository:

```json
{"role":"backend","device_id":"controller01","broker":"motioncue-broker","port":1883,"username":"backend","password":"YOUR_PASSWORD","web_bind":"127.0.0.1","web_port":8765}
```

```powershell
kubectl create secret generic motioncue-backend --from-file=config.json
kubectl apply -f monitoring/deploy/backend.yaml
kubectl port-forward --address 127.0.0.1 deployment/motioncue-backend 8765:8765
```

Open http://127.0.0.1:8765. The dashboard listens on loopback inside its pod and
has no Service. Kubernetes [controls who can port-forward](https://kubernetes.io/docs/tasks/access-application-cluster/port-forward-access-application-cluster/#authorization-and-security-considerations).
For an existing deployment, update the config Secret to use loopback, rebuild and
roll out the backend image, and remove the old `motioncue-backend` Service.
In another terminal, forward the broker:

```powershell
kubectl port-forward service/motioncue-broker 1883:1883
```

Set the Windows agent config to localhost:1883 and the agent credentials. Give
its local browser a different port, such as 8766. Start it with `--config`.
Use device credentials for the manual simulator.

For physical hardware, replace the broker forward with
`kubectl port-forward --address <laptop-LAN-IP> service/motioncue-broker 1883:1883`
and point both clients at that address. Limit the firewall rule to the private
LAN. Passwords on this example listener are unencrypted; configure Mosquitto TLS
and client `tls: true` before using an untrusted network. Port forwarding needs
restarting after broker pod replacement; use a stable LAN TCP endpoint for
unattended hardware recovery testing.

## Recovery and updates

`/healthz` checks HTTP responsiveness; `/readyz` checks broker connectivity.
Device/agent offline status is displayed instead of making the dashboard
unavailable. See the [Kubernetes probe documentation](https://kubernetes.io/docs/concepts/workloads/pods/probes/).

Delete the backend pod, restart its port forward, and verify the dashboard
recovers state while Windows continues processing gestures. Restart the broker and restore its port forward;
verify the agent/device reconnect disarmed and old events produce no keys.
These hardware checks have not been performed.

Build/load a new versioned image, then use:

```powershell
kubectl set image deployment/motioncue-backend backend=motioncue-backend:v2
kubectl rollout status deployment/motioncue-backend
kubectl rollout undo deployment/motioncue-backend
```

Keep one backend replica: browser mutation tokens are process-local. Scaling
requires shared request authentication or session affinity. Only one Windows
agent may own a device. Broker storage is deliberately ephemeral because device
commands and state must not replay after recovery.
