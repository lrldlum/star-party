Star Party CUDA benchmark (StackTogether stacker, CPU vs NVIDIA GPU)
======================================================================

What it does: makes 30 synthetic ASI2600MC-size light frames (6248 x 4176, 16-bit RGGB FITS, like the ASIAIR
writes), stacks them with the real Star Party engine on the CPU and on the GPU, then runs 2, 4 and 6 GPU stacks
at once. It reports stack times, frames per minute, GPU memory per stack and in total, checks that the GPU stack
matches the CPU stack, and stops cleanly if the GPU runs out of memory. It never contacts the Star Party server.

Steps
-----
1. Plug in the charger. In Armoury Crate pick Turbo (or Performance) and, if offered, the "Ultimate"/dGPU mode.
2. If you don't have Python 3.12: install it from https://www.python.org/downloads/windows/ (64-bit installer,
   tick "Add python.exe to PATH", Install Now; no admin needed).
3. Unzip this folder somewhere with at least 25 GB free, for example C:\starparty-cuda-bench
   (the temporary frames go to your TEMP folder on C:, which needs that space too; see Notes).
4. Double-click setup.bat. It checks the NVIDIA driver and Python and downloads about 2 GB of packages once
   (5-15 minutes). It should end with "CUDA OK: NVIDIA GeForce RTX ...".
5. Double-click run_benchmark.bat. It takes about an hour (CPU stacks are the slow part). Leave the laptop awake.
6. When it finishes, Notepad opens summary.txt. Send summary.txt and results.json from results\<date-time>\ back.

Notes
-----
- Quicker test run: open a Command Prompt in this folder and run   run_benchmark.bat --frames 10 --concurrency 1,2
- Only GPU:  run_benchmark.bat --skip-cpu      Other drive for temp files:  run_benchmark.bat --temp-dir D:\temp
- Each stack keeps its aligned frames on disk (about 0.3 GB per frame), so 6 stacks of 30 frames would need about
  56 GB. If the drive is smaller, that level uses fewer frames per stack and the summary says so; compare frames/min.
- All temporary data is deleted at the end, also after an error or Ctrl-C. To remove everything, delete this folder.
- Nothing here needs admin rights or changes system settings.
