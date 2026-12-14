# Running Raiker under WSL2 or on a VPS

The [desktop installers](getting-started.md) are the standard installation. Two other setups
run the **same single-owner host** (`raiker-web`) from a source checkout: inside
WSL2 on a Windows PC, or on a Linux virtual private server (VPS) you control.
Neither makes Raiker a hosted multi-user service, and there is still no Raiker
cloud account: the host, its encrypted data and its credentials stay on the
machine you install it on.

Both need Python 3.11+, Node.js 24+ and Git on that machine.

### WSL2 (Windows 10 21H2+ or Windows 11)

1. In an administrator PowerShell, install WSL2 with Ubuntu and restart when
   asked:

   ```powershell
   wsl --install -d Ubuntu-24.04
   ```

2. Open **Ubuntu** from the Start menu, then install the build tools and
   Node.js 24:

   ```bash
   sudo apt update && sudo apt install -y git python3 python3-venv python3-pip build-essential curl
   curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -
   sudo apt install -y nodejs
   ```

3. Clone and build Raiker **inside the Linux file system** (`~`, not
   `/mnt/c/…`: the Windows drive is much slower from WSL and its permissions do
   not protect Raiker's data):

   ```bash
   git clone https://github.com/sharRahul/Raiker.git ~/Raiker && cd ~/Raiker
   python3 -m venv .venv && . .venv/bin/activate
   python -m pip install -e .
   npm --prefix web ci && npm --prefix web run build
   ```

4. Start the host on loopback and open it from Windows:

   ```bash
   raiker-web --workspace ~/raiker-workspace --no-browser
   ```

   WSL2 forwards `localhost` to Windows, so open <http://127.0.0.1:8765/> in a
   Windows browser and complete setup there. The host stays on loopback; the
   same PC needs no remote access.

Notes for WSL2:

- **Models.** A model server running on Windows (Ollama, LM Studio) is reached
  from WSL at the Windows host's address, not `127.0.0.1`, unless WSL's
  mirrored networking is on (`networkingMode=mirrored` in `%UserProfile%\.wslconfig`).
  Hosted providers need nothing extra.
- **Credentials.** WSL usually has no unlocked Secret Service, so
  *This device* reports *Credential protection — private file*. Provider keys
  are still encrypted at rest; see [Troubleshooting](troubleshooting.md).
- **Starting it again.** WSL stops when its last terminal closes. Reopen
  Ubuntu, `cd ~/Raiker && . .venv/bin/activate`, and run `raiker-web` again,
  or keep it running with the systemd unit shown for a VPS below (enable
  systemd in WSL with `[boot] systemd=true` in `/etc/wsl.conf`).

### VPS (a Linux server you control)

Use a VPS with at least 2 vCPU, 4 GB of memory and 20 GB of disk running
Ubuntu 22.04/24.04 or Debian 12, and a hosted AI provider (a small VPS cannot
run useful local models). Run Raiker as its own unprivileged user.

1. Install the tools (as above for Ubuntu), then create the user and build:

   ```bash
   sudo adduser --disabled-password --gecos "" raiker
   sudo -iu raiker
   git clone https://github.com/sharRahul/Raiker.git ~/Raiker && cd ~/Raiker
   python3 -m venv .venv && . .venv/bin/activate
   python -m pip install -e .
   npm --prefix web ci && npm --prefix web run build
   exit
   ```

2. Run the host under systemd, **bound to loopback**:

   ```ini
   # /etc/systemd/system/raiker.service
   [Unit]
   Description=Raiker host
   After=network-online.target

   [Service]
   User=raiker
   WorkingDirectory=/home/raiker/Raiker
   ExecStart=/home/raiker/Raiker/.venv/bin/raiker-web --workspace /home/raiker/workspace --host 127.0.0.1 --port 8765 --no-browser
   Restart=on-failure
   NoNewPrivileges=true

   [Install]
   WantedBy=multi-user.target
   ```

   ```bash
   sudo systemctl daemon-reload && sudo systemctl enable --now raiker
   ```

3. **Reach it through an SSH tunnel** (recommended). Nothing is exposed to the
   internet; from your own computer:

   ```bash
   ssh -N -L 8765:127.0.0.1:8765 raiker-vps
   ```

   then open <http://127.0.0.1:8765/> and complete setup. The first person to
   create the owner account owns the instance, so do this before anything else
   can reach the port.

4. **Or reach it from another device.** Remote access needs two-step
   sign-in: through the tunnel, open **Settings → Security**, turn it on, then
   use **Remote access** to choose a way in, check it, and apply it. Restart
   the service to open it. Every device then signs in with your password **and**
   a code; there is no shared secret to set. See
   [Remote access](managing-the-host.md#remote-access).

   **Over a private network** (WireGuard, Tailscale): choose *Private
   network*, the VPS's private address, a port and a TLS certificate and key;
   Raiker serves HTTPS itself. Never a public address. Or as start options:

   ```ini
   # in raiker.service, replacing ExecStart
   ExecStart=/home/raiker/Raiker/.venv/bin/raiker-web --workspace /home/raiker/workspace --private-host 100.64.0.10 --private-port 8443 --tls-cert /home/raiker/tls/cert.pem --tls-key /home/raiker/tls/key.pem --no-browser
   ```

5. **Or behind a reverse proxy on the same machine** (Caddy, nginx). Choose
   *Reverse proxy* in Remote access, or give the proxy its listener as a start
   option, and point the proxy there, **never at port 8765**:

   ```ini
   ExecStart=/home/raiker/Raiker/.venv/bin/raiker-web --workspace /home/raiker/workspace --proxy-socket /run/raiker/proxy.sock --no-browser
   ```

   ```caddyfile
   raiker.example.com {
       reverse_proxy unix//run/raiker/proxy.sock
   }
   ```

   Every request on the proxy listener is remote, whatever headers it carries:
   HTTPS required (Caddy says so with `X-Forwarded-Proto`), rate limited,
   password recovery and host changes refused, HSTS added. The socket is
   created for its owner and group only (`0660`), so add the proxy's user to
   Raiker's group. `--proxy-port 8766` opens `127.0.0.1:8766` instead, for
   Windows or a proxy that cannot use a socket. Port 8765 stays for this
   computer: a request reaching it with a forwarding header is refused with
   what to change, and **Diagnostics** shows the refusals.

   A remote instance is still a single-owner instance:
   every action stays governed, approved and audited, and the owner password
   protects it — choose a strong one and turn on **Settings → Security &
   sign-in → Enroll in MFA**.

Update a WSL2 or VPS installation with `git pull`, `python -m pip install -e .`
and `npm --prefix web ci && npm --prefix web run build`, then restart
`raiker-web` (`sudo systemctl restart raiker`). Back up the workspace directory
first. Updating from a release before 2026-10-26 also needs
`python -m pip uninstall -y sqlcipher3-wheels` before the install: SQLCipher now
comes from the upstream `sqlcipher3` package (SQLCipher 4.19.0, SQLite 3.53.4,
FTS5), and both packages provide the same module. More: [Managing the host](managing-the-host.md#explicit-web-server-control).
