Star Party CUDA benchmark (StackTogether stacker, CPU vs NVIDIA GPU)
======================================================================

What it does: makes 30 synthetic ASI2600MC-size light frames (6248 x 4176, 16-bit RGGB FITS, like the ASIAIR
writes), stacks them with the real Star Party engine on the CPU and on the GPU, then runs 2, 4 and 6 GPU stacks
at once. It reports stack times, frames per minute, GPU memory, temperature and clocks, checks that the GPU stack
matches the CPU stack, and stops if the GPU runs out of memory or fills up. It never contacts the Star Party server.
Total time: about 45-90 minutes. The CPU part is the long one.

Steps
-----
1. Plug in the charger. In Armoury Crate pick Turbo (or Performance) and set GPU Mode to Ultimate (or Standard,
   not Eco).
2. Python 3.12 (64-bit). If you don't have it, download
     https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe
   and run it: tick "Add python.exe to PATH", then Install Now (installs for your user only, no admin).
   Python 3.11 and 3.13 also work. Python 3.14 will NOT work (the pinned NumPy 2.1.3 has no build for 3.14).
3. Unblock the zip before unzipping: right-click the zip > Properties > tick "Unblock" (bottom) > OK.
   Then unzip it, for example to C:\starparty-cuda-bench. Free disk space: see "Disk space" below.
4. Double-click setup.bat. If Windows shows "Windows protected your PC" (SmartScreen), click "More info" and then
   "Run anyway". It checks the NVIDIA driver and Python and downloads about 2 GB of packages once (5-15 minutes).
   It must end with "CUDA OK: NVIDIA GeForce RTX ..." and "Setup finished". If it says SETUP STOPPED, send a
   screenshot of the window.
5. Recommended, 1 minute: stop Windows from quietly moving GPU memory into normal RAM (that makes the "how many
   stacks at once" number wrong). Right-click the desktop > NVIDIA Control Panel > Manage 3D settings. Either:
   a) Simplest: on the "Global Settings" tab set "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback" >
      Apply. This applies to every program; after the benchmark you can set it back to "Driver Default".
   b) Only for the benchmark: "Program settings" tab > Add > Browse > pick the python.exe that setup printed at the
      end ("the program to add is: ...", also saved in python-for-nvidia-setting.txt in this folder; usually
      C:\Users\<you>\AppData\Local\Programs\Python\Python312\python.exe) > set "CUDA - Sysmem Fallback Policy"
      to "Prefer No Sysmem Fallback" > Apply. Do NOT pick venv\Scripts\python.exe: that is only a launcher, the GPU
      work runs in the python.exe above.
   (The benchmark also flags a level as SPILLED/INVALID if GPU memory gets about 93 % full, and SUSPECT if the GPU
   steps at k stacks take more than about 1.3 x k times a single stack -- a healthy full GPU only slows about
   linearly with k. Neither is counted as "fits", and the run stops there.)
6. Double-click run_benchmark.bat (SmartScreen again: More info > Run anyway). Leave it alone; the laptop is kept
   awake while it runs. To stop early, press Ctrl-C in the window. Please don't close the window instead.
7. When it finishes, Notepad opens summary.txt. In the same folder, results\<date-time>\, are log.txt and
   results.json. Send all three files (log.txt, summary.txt, results.json) back to Chief Of Staff in the
   Grok Bot chat.

Disk space
----------
- Each stack keeps its aligned frames on disk (about 0.31 GB per frame, ~11 GB per 30-frame stack) in your TEMP
  folder on C:. The 6-at-once level needs about 58 GB free; 4 at once ~39 GB; 1 stack ~13 GB.
- With less free space, that level runs with fewer frames per stack (the summary marks it "NOT comparable") or is
  skipped. To use another drive:  run_benchmark.bat --temp-dir D:\temp

Notes
-----
- Quicker test run: open a Command Prompt in this folder and run   run_benchmark.bat --frames 10 --concurrency 1,2
- Only GPU:  run_benchmark.bat --skip-cpu         Only CPU (e.g. if CUDA setup failed):  run_benchmark.bat --cpu-only
- Temporary data is deleted at the end, after an error, and after Ctrl-C. If a run was cut off anyway (power loss,
  window closed), the next run deletes its leftover spcb-run-* folder in TEMP and says how much it freed.
  You can also delete those folders in %TEMP% by hand.
- Nothing here needs admin rights or changes system settings (step 5 is an NVIDIA setting you choose and can undo).
- Numbers are only comparable between runs of the same kit version (VERSION.txt, also printed in summary.txt).
  Results from older zips (e.g. 90334e1 or e6ff72b) are NOT comparable with this one.
- To remove everything, delete this folder (and Python if you installed it only for this).
