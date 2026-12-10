# Re-run the GPU stacking check (iPhone API path) on the TUF live stack

Script on the box: /workspace/starparty/gpu_live/gpu_iphone_path_check.py (httpx only). Runner: /workspace/starparty/gpu_live/run_on_tuf.sh.
Both are copied to the TUF at C:\Users\justi\StarPartyLive\theme_live\ (gpu_check_v2.py is the current check script) and run in the WSL distro StarPartyLive as root.

## Endpoints it calls (the same ones mobile/src uses; every call sends `Authorization: Bearer <token>`)
1. POST /api/auth/signup {email, password, display_name, share_consent:true}, POST /api/auth/login -> {token}  (two throwaway @example.com accounts: host and phone)
2. Host: POST /api/parties {target:{name:"IC 342"}, voting:false}; POST /api/stacks {name, party_id}   (phase 2: only the host/co-host opens the stack)
3. Phone (mobile controller startUploadJob/usePartyStack): POST /api/parties/{id}/join; GET /api/stacks?party_id={id}; POST /api/stacks/{sid}/join {rig_id:null}
4. Phone upload, the resumable raw-bytes protocol the app always uses (mobile/src/asiair/streamUpload.ts; never multipart):
   POST /api/stacks/{sid}/subs/stream {upload_id, filename, size, rig:"asiair", frame_type:"light", restart:false, job_id} -> {token, offset}
   PUT  /api/stacks/{sid}/subs/stream/{token}  raw bytes, <= 4 MiB per request, header `Upload-Offset: <n>`  (409 + {offset} = resume)
   POST /api/stacks/{sid}/subs/stream/{token}/complete -> 202

## Steps
1. Frames: real-size lights, e.g. TUF C:\Users\justi\AppData\Local\StarPartyHost\data\stacks\5b9bc8842dff\raw (IC 342, 52.2 MB each; WSL path /mnt/c/Users/justi/AppData/Local/StarPartyHost/data/stacks/5b9bc8842dff/raw).
2. In WSL (root): `bash run-gpu-proof.sh /srv/starparty/gpu_check.py <frames_dir> 4` (run_on_tuf.sh). It starts an nvidia-smi sampler (every ~3 s) -> /srv/starparty/gpu_out/nvidia-smi.txt,
   runs the check inside `docker run --rm --network host repo-api:latest python /check.py --base https://app.polaroystarparty.com --frames /frames --n 4`
   (public URL, falls back to http://127.0.0.1:8751), then writes /srv/starparty/gpu_out/worker-log.txt.
   The script now stops by itself once all N lights are accepted (counter fixed in PR #51); the 900 s timeout is only a backstop.
3. Pass criteria: nvidia-smi shows GPU-Util >> 0 and memory > baseline (about 266 -> 1.8 GB) with the two python3.12 compute processes; `docker logs repo-worker-1 | grep "stack backend"` says `CUDA (NVIDIA GeForce RTX 2060)`;
   no "redoing it on the CPU" warnings in `docker logs repo-api-1` / `repo-worker-1`; stack manifest has 4 accepted lights and outputs/master.fits.
4. Clean up (admin API is localhost-only; it refuses from the internet): in the DB `delete from vote_vetoes where party_id=<id>; delete from framing_locks where party_id=<id>;` then
   `curl -X DELETE "http://127.0.0.1:8751/api/admin/parties/<id>?confirm_host_email=<host email>"` (also removes the stack dir) and `DELETE /api/admin/users/<uid>?confirm_email=<email>` for both accounts. Script output prints the emails/ids.

## Stack setup that makes it GPU (TUF)
- Image repo-api/worker:gpu-5664325 = nightfix image + CuPy 14.2.0 and CUDA 12.9 wheels (Dockerfile.gpu in branch cursor/theme-starlinked-palette).
- /srv/starparty/app/docker-compose.tuf.yml gives api and worker `devices: /dev/dxg`, volume `/usr/lib/wsl:/usr/lib/wsl:ro`, env STACK_BACKEND=cuda, LD_LIBRARY_PATH=/usr/lib/wsl/lib (no NVIDIA container toolkit needed on WSL2). The supervisor's compose file list includes this file, so restarts keep the GPU.
