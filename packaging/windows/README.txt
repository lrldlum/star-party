Star Party Host (Windows)
==========================

What it is: Star Party running on this laptop. Your frames and stacks stay in a folder
on this PC. Guests can send frames to you. The ASIAIR is only read, never written to.
This build is for Justin's ASUS TUF Gaming A15 (64-bit Windows, NVIDIA GPU). It is a
portable folder: no installer, no tray icon, no auto-update, and it is not signed.

Nothing here needs admin rights. The app does not add firewall rules, registry keys,
services or scheduled tasks, and it does not change Windows settings. The only question
Windows may ask is the firewall prompt below, and you answer it yourself.

Steps
-----
1. Plug in the charger. In Armoury Crate pick Performance or Turbo, and set GPU Mode to
   Ultimate or Standard (not Eco). Eco mode hides the NVIDIA GPU from CUDA.
2. Python is already in the zip: the official embeddable package for 3.12.10
   (python\python.exe), the same minor line as the full installer
   python-3.12.10-amd64.exe. You do not download Python and you do not need a network
   after unzip. Python 3.14 will NOT work (the pinned NumPy 2.1.3 has no build for 3.14).
3. Unblock the zip before unzipping: right-click the zip > Properties > tick "Unblock"
   (at the bottom) > OK. Then unzip it, for example to C:\StarPartyHost. A path with
   spaces is fine.
4. Double-click setup.bat. If Windows shows "Windows protected your PC" (SmartScreen,
   because this alpha is unsigned), click "More info" and then "Run anyway".
   Setup does not install anything and does not need admin or the internet. It checks
   that python\python.exe, the import path, and bin\cloudflared.exe are in this folder.
   It must end with "Setup finished". Optional: setup.bat -CpuOnly tells start_host.bat
   to skip CuPy. Otherwise start_host.bat tries CuPy and uses the CPU stacker if that
   import fails. The tunnel is the only part that needs the internet, and only when
   you turn it on.
5. Recommended, 1 minute, so Windows does not quietly move GPU memory into normal RAM:
   right-click the desktop > NVIDIA Control Panel > Manage 3D settings. Either:
   a) Simplest: on the "Global Settings" tab set "CUDA - Sysmem Fallback Policy" to
      "Prefer No Sysmem Fallback" > Apply. This applies to every program. After you are
      done you can set it back to "Driver Default".
   b) Only for Star Party: "Program settings" tab > Add > Browse > pick the python.exe
      that setup printed at the end ("the program to add is: ...", also saved in
      python-for-nvidia-setting.txt in this folder; usually
      C:\Users\<you>\AppData\Local\Programs\Python\Python312\python.exe) > set
      "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback" > Apply.
      Do NOT pick venv\Scripts\python.exe: that file is only a launcher. The GPU work
      runs in the python.exe above.
6. Double-click start_host.bat (SmartScreen again: More info > Run anyway). Leave the
   window open. It starts the host and opens the browser on the host page. Closing the
   window stops the host. To stop cleanly, press Ctrl-C in the window.
   If Windows Defender Firewall asks, tick Private networks and click Allow access.
   That is the only system question. The app itself changes nothing.
   The text on the host page is the same reminder: "Windows may ask to allow Star Party
   Host on private networks. Click Allow access."

Where the data lives
---------------------
By default everything is under
  %LOCALAPPDATA%\StarPartyHost
for example C:\Users\<you>\AppData\Local\StarPartyHost
That folder holds config.json, secrets.json (the host key; do not send this file),
logs\host.log, and the data folder of frames and stacks.

To put the frames on another drive, quit the host, edit config.json, and set
  "data_dir": "D:\\StarPartyData"
Then start the host again. config.json, secrets.json and the logs stay in
StarPartyHost. The app creates the data folder.

Disk cap: disk_cap_gb in config.json (100 means 100 GB). 0 means no cap. The host
also stops pulling new frames when the drive has less than min_free_gb free
(5 by default). When the disk is full, nothing is deleted. Free some space, or raise
disk_cap_gb, and pulling starts again on its own.

Three ways to connect the ASIAIR
---------------------------------
1. ASIAIR hotspot. The camera's own Wi-Fi, address 10.0.0.1. Join the ASIAIR_...
   network on this laptop. The laptop then has no internet and no venue LAN, unless
   you also plug in an Ethernet cable.
   Works: pulling frames off the ASIAIR, the host page on this laptop, and guests who
   joined the same hotspot (they use the 10.0.0.x address).
   Does not work: the Cloudflare quick tunnel (it needs internet), and guests who are
   only on the venue Wi-Fi.

2. ASIAIR in Wi-Fi Bridge mode. The ASIAIR joins your home or venue Wi-Fi. This laptop
   stays on that same Wi-Fi, so it keeps internet.
   Works: pulling frames, LAN mode for guests on the same Wi-Fi, and the quick tunnel.

3. Venue Wi-Fi. Everyone is on the site's network, and the ASIAIR is in station mode
   on that same Wi-Fi.
   Works: pulling frames when the ASIAIR is on this network. LAN mode works when the
   venue lets laptops talk to each other. Many guest networks block that. If a guest
   cannot open the host address, turn the quick tunnel on (that needs internet).

Guest laptops use the same zip. They double-click start_uploader.bat instead of
start_host.bat. The uploader page is http://127.0.0.1:8742/ on that laptop.

How to send logs
----------------
Send logs\host.log from %LOCALAPPDATA%\StarPartyHost (or from the folder you set with
STARPARTY_HOME, if you used that). Do not send secrets.json. It contains the host key.
If setup stopped, send a screenshot of that window as well.

Notes
-----
- The window must stay open while the host is running.
- To remove the app, delete this folder. Delete %LOCALAPPDATA%\StarPartyHost as well
  if you want the frames gone. Uninstall Python only if you installed it just for this.
- setup.bat -CpuOnly skips the CUDA packages and stacks on the CPU. That is how the
  automated test runs. On the TUF, use plain setup.bat so the GPU packages install.
- Numbers and behaviour of a real GPU are checked on the TUF, not in the cloud build.
  After setup, the GPU check is:  venv\Scripts\python.exe check_gpu.py
